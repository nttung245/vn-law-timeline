-- Vào một ngày bất kỳ, một điều khoản có nhiều nhất một phiên bản.

with ordered as (
    select
        provision_id,
        valid_from,
        valid_to,
        row_number() over versions as version,
        lag(valid_to) over versions as previous_end
    from {{ ref('provision_versions') }}
    window versions as (partition by provision_id order by valid_from nulls first, valid_to nulls last)
)

select *
from ordered
where
    valid_from >= valid_to
    or (version > 1 and (valid_from is null or previous_end is null or valid_from < previous_end))
