# Tìm kiếm truyện bằng F2LLM

Frontend gọi `GET /api/v1/search/embedding?query=...&page=1&limit=10`. Backend chuyển câu tìm kiếm đến dịch vụ nội bộ `f2-ranker:8090/rank`. Tại đây, F2LLM chạy trên CPU, tạo vector cho câu hỏi rồi dùng pgvector để xếp hạng truyện theo khoảng cách cosine. Dịch vụ trả về các ID theo thứ tự và tổng số truyện đã lập chỉ mục. Backend lấy thông tin từng truyện và trả kết quả cho frontend.

### Chạy và kiểm thử

Từ thư mục `f2llm/`, chạy `uv run --frozen --python 3.12 python -m pytest -q` để test. Để chạy ứng dụng trực tiếp, điền `.env` theo `.env.example`, trỏ `MODEL_DIR` tới thư mục có `model.onnx` và `tokenizer.json` rồi chạy `uv run --env-file .env uvicorn src.main:app --port 8090`. PostgreSQL cần có migration của backend và RabbitMQ cần truy cập được.

Dockerfile tải model và kiểm tra checksum khi build. Cả hai ứng dụng dùng một file `docker-compose.yaml` ở gốc repo. Workflow F2LLM chỉ phát hành service `f2-ranker`. Workflow backend chỉ phát hành `mytruyen-be`. Thay đổi Compose hoặc logic phát hành chung kích hoạt cả hai.

### Giao tiếp nội bộ

- Backend gọi HTTP `GET /rank` với `query`, `page` và `limit`. Kết quả gồm `ids` theo thứ tự liên quan và `total`. Tìm kiếm cần kết quả ngay trong cùng request, nên HTTP phù hợp ở đây.
- Docker dùng `GET /ready` để kiểm tra khả năng truy cập cơ sở dữ liệu của dịch vụ. Cổng 8090 chỉ phục vụ trên mạng Docker nội bộ.
- Khi import truyện, backend hoặc crawler chỉ cần commit giao dịch. Consumer trên RabbitMQ đảm nhiệm phần tạo vector nền.

### Vị trí mã nguồn

| Thư mục | Nội dung |
| --- | --- |
| `f2llm/src/` | HTTP API, model encoder, consumer RabbitMQ của dịch vụ. Dockerfile nằm ở `f2llm/`. |
| `f2llm/tools/catalog/` | Công cụ tính vector, xuất và nạp danh mục theo lô. Từ `f2llm/`, chạy `uv run python -m tools.catalog.build_seed --help` để xem tham số. |
| `deploy/f2-search/` | Script phát hành và kiểm tra API, cấu hình triển khai và SQL mà migration sử dụng. |

### Khi ứng dụng đang chạy

- `encoder.py` chạy model F2LLM-v2-80M bản INT8.
- `api.py` cung cấp hai endpoint nội bộ. `GET /rank` xếp hạng truyện và `GET /ready` kiểm tra dịch vụ. Tiến trình này cũng tự cập nhật vector khi tên truyện, tác giả hoặc phần giới thiệu thay đổi.
- `schema.sql` định nghĩa bảng PostgreSQL `mytruyen_search.book_embedding` để lưu vector 320 chiều của mỗi truyện.

### Từ giao dịch import đến vector

1. Khi crawler hoặc API ghi một truyện đã xuất bản, trigger PostgreSQL thêm `book_id` vào bảng `mytruyen_search.embedding_outbox` ngay trong giao dịch ghi truyện. Nếu import rollback, dòng sự kiện cũng rollback. Sửa tên truyện, tác giả, phần giới thiệu hoặc xuất bản một bản nháp cũng tạo sự kiện.
2. Tiến trình chuyển tiếp trong `jobs.py` đọc các sự kiện đã commit và gửi thông điệp JSON, ví dụ `{"book_id": 12345}`, vào queue riêng `mytruyen.embedding.books`. Nó chỉ xóa dòng outbox sau khi RabbitMQ xác nhận đã nhận thông điệp. Khi outbox trống, nó chờ 0,5 giây trước khi kiểm tra lại.
3. Consumer F2LLM nhận từng thông điệp, đọc dữ liệu hiện tại của truyện và so mã nội dung với vector đã lưu. Nếu cần cập nhật, nó tính embedding và ghi vào pgvector, rồi mới xác nhận thông điệp. Khi một truyện đã bị ẩn, đã bị xóa hoặc đã có vector đúng nội dung, consumer xác nhận và bỏ qua.
4. Các truyện còn thiếu vector ở thời điểm migration được đưa vào cùng queue với mức ưu tiên thấp hơn truyện mới. Queue tìm kiếm tách biệt với queue crawl chương.

### Khi nào cần chạy shell script?

| Script | Ai chạy và khi nào? |
| --- | --- |
| `release.sh` | GitHub Actions gọi trên VPS khi triển khai phiên bản mới. Mỗi pipeline cập nhật image của riêng service vừa build, rồi gọi `probe.py` để kiểm tra API công khai. |
| `import.sh` | Dùng khi nạp hàng loạt vector đã tính sẵn. Trong lần nạp đầu, `build_seed.py` tạo vector trên máy local, `export_seed.py` xuất tệp CSV nén và `import.sh` nạp tệp đó vào PostgreSQL trên VPS. |

Một yêu cầu tìm kiếm thông thường chỉ đi qua backend, dịch vụ F2LLM và PostgreSQL. Khi danh mục thay đổi sau lần nạp đầu, consumer RabbitMQ trong `jobs.py` tự xử lý.
