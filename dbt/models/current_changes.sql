{{ config(materialized='view') }}

-- Những thay đổi đang được tin dùng, gom về một dạng chung cho `provision_versions`.

-- Mỗi tỉnh có một "92/2025/QĐ-UBND" riêng. Chỉ nhìn số hiệu thì không biết là của tỉnh nào, và trộn hai
-- tỉnh vào một lịch sử thì sai, nên các văn bản này để ngoài tới khi mã có thêm cơ quan ban hành.
{%- set local_number = "'" ~ var('local_number') ~ "'" %}

select
    c.target_document as document,
    -- Chuỗi rỗng là cả văn bản.
    coalesce(c.target_provision, '') as provision,
    c.action,
    c.effective_from as day,
    c.source_document || '#' || c.source_provision as source,
    c.recorded_at
from {{ source('lake', 'change_events') }} as c
-- Một văn bản có thể đã qua nhiều phiên bản bộ trích. Chỉ lấy kết quả của bản xử lý nó gần nhất.
inner join {{ source('lake', 'documents') }} as d
    on c.document_id = d.document_id and c.extractor = d.extractor
where c.status = 'accepted' and not regexp_like(c.target_document, {{ local_number }})

union all

-- vbpl.vn ghi sẵn ngày hết hiệu lực của cả văn bản, kể cả khi ta chưa tải văn bản gây ra việc đó.
-- Đây là ngày đầu tiên không còn hiệu lực, giống `effective_from` của một thay đổi `expire`.
select
    source_document as document,
    '' as provision,
    'expire' as action,
    effective_to as day,
    'vbpl.vn' as source,
    recorded_at
from {{ source('lake', 'documents') }}
where effective_to is not null and not regexp_like(source_document, {{ local_number }})
