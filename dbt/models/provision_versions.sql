{{ config(materialized='table', table_type='iceberg', format='parquet') }}
{#- Unit test ghi ra một bảng tạm loại Hive, loại này không nhận giờ chính xác hơn mili giây. #}
{%- set recorded_at_type = 'timestamp(3)' if model.resource_type == 'unit_test' else 'timestamp(6)' %}

-- Đổi các lần thay đổi thành các khoảng ngày. Mỗi ngày có thay đổi là một mốc, và giữa hai mốc là một
-- phiên bản. Một thay đổi ảnh hưởng tới điều khoản theo vị trí của nó so với điều khoản đó:
--
--   chính nó hoặc cấp chứa nó    bãi bỏ thì điều khoản hết hiệu lực, bổ sung thì điều khoản bắt đầu có
--   phần nằm bên trong           lời văn đổi nên có phiên bản mới, nhưng điều khoản vẫn còn

with

documents as (
    select
        source_document as document,
        effective_from,
        recorded_at
    from {{ source('lake', 'documents') }}
    where not regexp_like(source_document, '{{ var('local_number') }}')
),

-- Mọi điều khoản từng bị đổi, các cấp chứa nó, và mọi văn bản đã biết.
provisions as (
    select
        c.document,
        array_join(slice(split(c.provision, '.'), 1, levels.depth), '.') as provision
    from {{ ref('current_changes') }} as c
    cross join unnest(sequence(0, cardinality(split(c.provision, '.')))) as levels (depth)
    union
    select document, '' from documents
),

effects as (
    select
        p.document,
        p.provision,
        c.day,
        c.action,
        c.source,
        c.recorded_at,
        c.provision in ('', p.provision) or starts_with(p.provision, c.provision || '.') as covers
    from provisions as p
    inner join {{ ref('current_changes') }} as c
        on p.document = c.document
        and (
            c.provision in ('', p.provision)
            or p.provision = ''
            or starts_with(p.provision, c.provision || '.')
            or starts_with(c.provision, p.provision || '.')
        )
),

milestones as (
    select
        document,
        provision,
        day,
        -- null là mốc này không quyết định việc còn hay hết, chỉ đổi lời văn.
        case
            when bool_or(covers and action in ('repeal', 'expire')) then false
            when bool_or(covers and action = 'insert') then true
        end as decides,
        array_sort(array_agg(distinct source)) as sources,
        array_sort(array_agg(distinct action)) as actions,
        max(recorded_at) as recorded_at
    from effects
    group by document, provision, day

    union all

    -- Bản gốc, trước mọi thay đổi.
    select
        document,
        provision,
        null,
        null,
        cast(array[] as array(varchar)),
        cast(array[] as array(varchar)),
        null
    from provisions
),

states as (
    select
        *,
        last_value(decides) ignore nulls over (
            partition by document, provision order by day nulls first
            rows between unbounded preceding and current row
        ) as decided,
        lead(decides) over following as next_decides,
        lead(day) over following as next_day,
        lead(sources) over following as next_sources,
        lead(actions) over following as next_actions,
        lead(recorded_at) over following as next_recorded_at
    from milestones
    window following as (partition by document, provision order by day nulls first)
),

versions as (
    select
        s.*,
        -- Văn bản chưa có hiệu lực thì sửa đổi tới nó cũng chưa.
        greatest(coalesce(s.day, d.effective_from), coalesce(d.effective_from, s.day)) as valid_from,
        -- Chưa có mốc nào quyết định thì điều khoản vốn đã có. Riêng bản gốc của một điều khoản mà thay đổi
        -- đầu tiên là "bổ sung" thì không tồn tại.
        coalesce(s.decided, s.day is not null or not coalesce(s.next_decides, false)) as in_force,
        d.recorded_at as document_recorded_at
    from states as s
    left join documents as d on s.document = d.document
)

select
    if(provision = '', document, document || '#' || provision) as provision_id,
    document,
    nullif(provision, '') as provision,
    valid_from,
    next_day as valid_to,
    sources as started_by,
    actions as start_actions,
    coalesce(next_sources, cast(array[] as array(varchar))) as ended_by,
    coalesce(next_actions, cast(array[] as array(varchar))) as end_actions,
    -- Lần ghi nhận muộn nhất trong những gì tạo nên dòng này.
    cast(greatest(
        coalesce(recorded_at, next_recorded_at, document_recorded_at),
        coalesce(next_recorded_at, recorded_at, document_recorded_at)
    ) as {{ recorded_at_type }}) as recorded_at
from versions
where in_force and (valid_from is null or next_day is null or valid_from < next_day)
