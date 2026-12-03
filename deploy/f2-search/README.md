# Tìm kiếm truyện bằng F2LLM

Frontend gọi `GET /api/v1/search/embedding?query=...&page=1&limit=10`. Backend chuyển câu tìm kiếm đến dịch vụ nội bộ `f2-ranker:8090/rank`. Tại đây, F2LLM chạy trên CPU, tạo vector cho câu hỏi rồi dùng pgvector để xếp hạng truyện theo khoảng cách cosine. Dịch vụ trả về các ID theo thứ tự và tổng số truyện đã lập chỉ mục. Backend lấy thông tin từng truyện và trả kết quả cho frontend.

### Khi ứng dụng đang chạy

- `encoder.py` chạy model F2LLM-v2-80M bản INT8.
- `service.py` cung cấp hai endpoint nội bộ. `GET /rank` xếp hạng truyện và `GET /ready` kiểm tra dịch vụ. Tiến trình này cũng tự cập nhật vector khi tên truyện, tác giả hoặc phần giới thiệu thay đổi.
- `schema.sql` định nghĩa bảng PostgreSQL `mytruyen_search.book_embedding` để lưu vector 320 chiều của mỗi truyện.

### Khi nào cần chạy shell script?

| Script | Ai chạy và khi nào? |
| --- | --- |
| `release.sh` | GitHub Actions gọi trên VPS khi triển khai phiên bản mới. Script cập nhật image của backend và dịch vụ F2LLM theo cùng một commit, rồi gọi `probe.py` để kiểm tra API công khai. |
| `import.sh` | Dùng khi nạp hàng loạt vector đã tính sẵn. Trong lần nạp đầu, `build_seed.py` tạo vector trên máy local, `export_seed.py` xuất tệp CSV nén và `import.sh` nạp tệp đó vào PostgreSQL trên VPS. |

Một yêu cầu tìm kiếm thông thường chỉ đi qua backend, dịch vụ F2LLM và PostgreSQL. Khi danh mục thay đổi sau lần nạp đầu, tiến trình cập nhật trong `service.py` tự xử lý.
