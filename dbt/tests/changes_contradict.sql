{{ config(severity='warn') }}

-- Những thay đổi không thể cùng đúng, thường do bộ trích đọc sai. Chỉ cảnh báo, vì bảng vẫn dựng được và
-- cần người đọc lại văn bản nguồn.

with changes as (
    select *, split_part(source, '#', 1) as source_document
    from {{ ref('current_changes') }}
)

-- Một văn bản vừa sửa vài điều vừa cho cả văn bản đó hết hiệu lực trong cùng ngày. Từng gặp: "Bãi bỏ Mẫu
-- TP-CC-35 ban hành kèm theo Thông tư số 05/2025/TT-BTP" bị hiểu thành bãi bỏ cả thông tư.
select
    whole.document,
    whole.source,
    whole.day,
    'vừa sửa vừa bãi bỏ cả văn bản' as problem,
    count(*) as changes
from changes as whole
inner join changes as part
    on whole.document = part.document
    and whole.source_document = part.source_document
    and whole.day = part.day
where whole.action = 'expire' and part.action != 'expire'
group by whole.document, whole.source, whole.day

union all

-- Sửa một điều khoản đã bị bãi bỏ từ trước, mà không có lần bổ sung lại nào ở giữa.
select
    part.document,
    part.source,
    part.day,
    'sửa điều khoản đã hết hiệu lực' as problem,
    count(*) as changes
from changes as part
inner join changes as gone
    on part.document = gone.document
    and part.day > gone.day
    and (
        gone.provision in ('', part.provision)
        or starts_with(part.provision, gone.provision || '.')
    )
where
    part.action in ('amend', 'replace_text')
    and gone.action in ('repeal', 'expire')
    and not exists (
        select 1
        from changes as back
        where
            back.document = part.document
            and back.action = 'insert'
            and back.day between gone.day and part.day
            and (back.provision = part.provision or starts_with(part.provision, back.provision || '.'))
    )
group by part.document, part.source, part.day
