# Nhãn cho việc trích thay đổi

Có ba tập, mỗi tập một thư mục:

- `dev`: 60 văn bản, để đọc thoải mái khi sửa regex và prompt. Bảy văn bản đầu được chọn bằng tay.
- `test`: 240 văn bản chọn ngẫu nhiên. Đừng sửa regex hay prompt sau khi đã xem lỗi ở đây.
- `train`: 165 văn bản để huấn luyện LoRA, chọn bằng `vnlaw sample-train` từ các ngày DAG đã chạy. Không
  có văn bản nào của `dev`, `test`, của lĩnh vực lao động, hay văn bản hợp nhất. Chưa có nhãn.

Khi huấn luyện, `dev` là tập valid: dùng để chọn bản tốt nhất và biết lúc nào nên dừng.
`tests/test_train_set.py` báo lỗi nếu một văn bản nằm ở hai tập.

Trong mỗi tập:

- `sample.txt`: danh sách văn bản, sinh bởi `vnlaw sample`.
- `docs/`: văn bản đã tách, sinh bởi `vnlaw fetch`. Của `train` thì không đưa vào git.
- `gold/`: nhãn, mỗi văn bản một file. Đây là phần làm bằng tay.

## Một file nhãn

```text
reviewed: yes
target: 174/2024/NĐ-CP

amend   #dieu-41        dieu-1
insert  #dieu-44a       dieu-4
expire  74/2024/NĐ-CP   dieu-5.khoan-2   2026-01-01
```

Các cột là hành động, đích, nguồn, và ngày. Chỉ ghi ngày khi nó khác ngày hiệu lực của chính văn
bản đang đọc. Đích bắt đầu bằng `#` thì thuộc văn bản ở dòng `target`. Phần sau `//` là ghi chú.

Văn bản không gây ra thay đổi nào vẫn cần nhãn: ghi `reviewed: yes` và không có dòng thay đổi.

## Chọn hành động

| Hành động | Dùng khi | Ví dụ |
|---|---|---|
| `amend` | thay lời văn của điều khoản đã có, kể cả thay cả một mẫu | "Sửa đổi, bổ sung khoản 1 Điều 2 như sau" |
| `insert` | thêm điều khoản mới. Đích là mã của điều khoản **mới** | "Bổ sung điểm g vào sau điểm e khoản 1" |
| `replace_text` | thay hoặc bỏ một cụm từ, phần còn lại giữ nguyên | "Thay thế cụm từ … tại khoản 3 Điều 7" |
| `repeal` | bãi bỏ một phần văn bản | "Bãi bỏ Chương IV" |
| `expire` | cả văn bản hết hiệu lực. Đích không có `#` | "Nghị định số 74/2024/NĐ-CP hết hiệu lực" |

## Quy ước

- Mỗi điều khoản đích một dòng. "Sửa đổi khoản 4 và khoản 5" là hai dòng.
- Ghi nấc nhỏ nhất mà văn bản gọi tên. "Sửa đổi điểm b" của khoản 2 Điều 7 là
  `#dieu-7.khoan-2.diem-b`, không ghi thêm `#dieu-7`.
- Dòng dẫn như "Sửa đổi, bổ sung một số điều của Luật …" không phải là thay đổi.
- Điểm "đ" ghi là `diem-dd`, để phân biệt với điểm "d".
- Mã khác: `phu-luc-i`, `chuong-iv`, `chuong-iii.muc-4a`, `mau-07`, và `bang-2` cho bảng lương.
- Văn bản đời cũ chia theo phần và tiết: `phan-iv.muc-1`, `phan-ii.khoan-1.tiet-1-2`. Số mẫu chép như
  văn bản ghi: "Mẫu số 1" là `mau-1`, "Mẫu số 01" là `mau-01`.
- Quy định chuyển tiếp ("hồ sơ đã nộp thì tiếp tục theo …") không phải là thay đổi.
- Văn bản hợp nhất chỉ chép lại luật đã sửa, nên tự nó không gây ra thay đổi nào.
- Đính chính số thứ tự không phải là thay đổi.
- "Bãi bỏ" đúng điều khoản mà chính văn bản đó vừa sửa là bỏ lời văn cũ. Chỉ ghi `amend`, không ghi `repeal`.

`score` chỉ tính file có `reviewed: yes`, trừ khi thêm `--include-unreviewed`.

## Trạng thái

Cả 50 văn bản `dev` tách được đều có nhãn, 501 dòng, mang dấu `reviewed: ai`. Ngày 02/01/2027, hai Opus
5.6 đọc nguyên văn và viết nhãn độc lập, không thấy bản nháp: trùng nhau 487 trên 489 thay đổi, và trùng
hết với 27 nhãn nháp trước đó. Chưa có người duyệt, và cùng một loại model có thể sai giống nhau. Ai đọc
và kiểm một file thì đổi nó thành `reviewed: yes`.

10 văn bản khác trong mẫu chưa tách được: chín văn bản cũ không chia theo Điều, một văn bản thiếu ngày
ban hành.
