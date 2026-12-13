# Quy trình hiện hành LEZ-first

**[Bộ khảo sát N360](CAMPAIGN_N360.md)** gồm 10 tuyến A, 8 tuyến B và 12 tuyến C. N60 được giữ riêng để đối chứng.

Mở `work/notebooks/09_automate_project.ipynb`. Bộ điều phối chạy các bước độc lập và giữ cache/báo cáo sau từng bước. Không gửi HTTP và không xây chu trình lái.

| Notebook | Chức năng |
|---|---|
| 03_boundaries | LEZ 2027/2030, QA proxy, lịch sử V/N có guard |
| 04_build_motorcycle_network | Chuẩn hóa OSM, graph có hướng/hạn chế rẽ |
| 05_sampling_2030 | 360 ứng viên A120/B120/C120 theo LEZ-first |
| 06_select_30_routes | 30 đề xuất A10/B8/C12, C1–C7 và độ nhạy |
| 07_field_workflow | Checklist, bằng chứng, cập nhật và chọn lại |
| 08_process_measurements | CSV/GPS/tốc độ, map matching và chỉ tiêu |
| 09_automate_project | Kiểm tra/chạy/tiếp tục toàn bộ |
| 10_random_baseline | M0: 1.000 bộ 30 ngẫu nhiên cùng quota; Python thường, chạy riêng |
| 11_random_comparison_plots | Đọc M0, chia khoảng D và vẽ quan hệ D với độ phủ/chiều dài; không bốc lại mẫu |
| 12_selection_benchmarks | M1/M2b dùng cùng quota RC, đối chiếu M2a đã lưu; M2/M3 chạy độc lập; kiểm/trích M4/M5 từ lịch sử bộ 30; không thay bộ gốc |

A=KV1/KV2/KV3 thí điểm 2027; B=LEZ 2030 trừ A; C=Hà Nội ngoài LEZ 2030. Toàn Vành đai 1 là giai đoạn 2028–2029. B chứa cả phần Vành đai 1 chưa thuộc A và phần mở rộng Vành đai 2–3. Hình học OSM là proxy kỹ thuật có dải bất định; không tự xác nhận GIS pháp lý hoặc quyền xe máy.

Giữ 360 theo A120/B120/C120 và 30 theo **18 trong/12 ngoài**, cụ thể A10/B8/C12. Ma trận có 12 ô; [giới hạn A×RC1](A_RC1_LIMITATION.md) đã được ghi nhận kèm số liệu và lý do. Có chiều dài mạng RC1 trong A nhưng chưa có phần đủ sinh tuyến theo quy tắc hiện tại; giữ ô/mẫu số và báo 11/12 ô có tuyến. V/N và điều chỉnh dân cư cũ chỉ là đối chiếu lịch sử.

Xem [điều phối](PROJECT_AUTOMATION.md), [sinh 360](SAMPLING_ABC.md), [chọn 30](SELECTION_30.md), [bằng chứng](FIELD_WORKFLOW.md), [GPS](TRIP_PROCESSING.md). Cài môi trường theo [work/docs/setup/PYQGIS_SETUP.md](../setup/PYQGIS_SETUP.md).

Đối chứng OSMnx: [kết quả kiểm tra mạng, A×RC1 và tốc độ theo loại xe](OSMNX_AUDIT.md).

T2: [hướng dẫn chạy từng tuyến](ROUTE_INSTRUCTIONS.md), tích hợp notebook 09 mục 7 và bước `route_instructions` trong bộ điều phối.

T3: [lịch, biểu mẫu và bảng tiến độ tổ hợp](SURVEY_COVERAGE.md), tích hợp notebook 07–09; notebook 09 mục 8 xem lịch dự kiến, tổ hợp còn thiếu và lý do từng chuyến.

T5: [RPA/PKE, SAFD và cách tổng hợp chỉ tiêu vận hành](OPERATING_METRICS.md), tích hợp xử lý chuyến và notebook 08–09. Notebook 09 mục 9 có bước chạy dữ liệu thực và kiểm tra công thức riêng.

M0: [protocol và cách chạy](RANDOM_BASELINE.md), [kết quả ngày 14/12/2026](../results/M0_N360.md). Mỗi bộ có A10/B8/C12, kiểm điều kiện chung và lưu đầy đủ ID/chỉ tiêu. Không lọc theo D hoặc ép số ô vật chất.

M1–M5: [quy tắc, công thức và cách chạy](SELECTION_BENCHMARKS.md). Các mã M là phương pháp, không phải trọng số; không cần chạy theo số thứ tự. M1 dùng quota vùng × RC và ưu tiên tuyến tập trung vào ô mục tiêu; M2 tối thiểu D, với M2a là kết quả gốc và M2b có thêm quota RC; M3 tối đa chiều dài RC phủ mới; M4/M5 là trước/sau hoán đổi trong cùng lịch sử đã kiểm.

Đọc [tổng quan](../PROJECT_OVERVIEW.md), [hướng dẫn sử dụng](../../HUONG_DAN_SU_DUNG_WORK.md) và [bắt đầu trên máy mới](../setup/GETTING_STARTED.md) để phân biệt mã nguồn trên GitHub với dữ liệu/bundle phải khôi phục tại máy. Notebook 09 cần mạng/cache phụ trợ trước; phần V/N/chuẩn hóa cũ không định nghĩa lại A/B/C hiện hành.
