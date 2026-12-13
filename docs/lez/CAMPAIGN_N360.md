# Bộ 30 tuyến khảo sát từ N360

Cập nhật ngày 14/12/2026. Bộ N360 dùng cho kế hoạch khảo sát, chỉ dẫn hành trình và kiểm tra GPS. N60 là bộ đối chứng lịch sử. Cả hai cùng dùng mạng OSM ngày 01/10/2026 theo giờ UTC và trọng số C1–C7 lần lượt 25, 15, 15, 15, 10, 10 và 10 điểm trên tổng 100 điểm.

| Bộ 30 | D | Hành trình (km) | RC không trùng (km) | Độ phủ RC |
|---|---:|---:|---:|---:|
| N360 • khảo sát | 0,082954 | 295,443 | 264,428 | 1,1791% |
| N60 • đối chứng | 0,365187 | 274,031 | 240,899 | 1,0742% |

Chiều dài hành trình tính các lượt đi trên từng tuyến, chưa cộng quãng đường di chuyển giữa hai tuyến. Độ phủ tính chiều dài RC không trùng trên tổng 22.425,963 km mạng RC. D càng nhỏ thì cơ cấu chiều dài theo vùng và loại đường càng gần mạng tham chiếu.

## Danh sách chính

| Vùng | Số tuyến | Mã tuyến theo thứ tự số |
|---|---:|---|
| A | 10 | A10, A29, A33, A36, A37, A72, A77, A97, A100, A103 |
| B | 8 | B11, B20, B28, B54, B78, B88, B95, B102 |
| C | 12 | C04, C08, C12, C24, C39, C54, C83, C84, C86, C104, C114, C118 |

Trong 30 mã chỉ có A10, B20, C04, C08 và C12 cùng xuất hiện ở N60. Cả 30 tuyến dùng chung mã băm mới của bộ dữ liệu N360. Khi nhập dữ liệu hãy dùng lịch và biểu mẫu N360 mới, kể cả với năm mã trùng.

## Cách lấy đúng tệp

1. Mở thư mục `work` trong VS Code. Chạy [notebook 09](../../notebooks/09_automate_project.ipynb) từ đầu đến cuối, giữ `force=False`. Cần mạng đường và dữ liệu nguồn như trong [hướng dẫn thiết lập](../setup/GETTING_STARTED.md).
2. Kiểm tra dòng `consistent_pre_survey` và tên `N360` ở cuối notebook. Nếu dừng giữa chừng, chạy lại để dùng những bước đã qua kiểm tra.
3. Mở các đường dẫn dưới đây trong `work`. Các liên kết `current_*` được cập nhật sau khi kiểm tra thành công. Thư mục sinh tự động chỉ có ở máy đã chạy.
4. Giữ nguyên tệp mẫu. Khi có chuyến đo thật, điền bản sao theo [hướng dẫn chuyến đo](TRIP_PROCESSING.md). Giữ đúng `route_id`, `route_version` và `source_bundle_sha256`. Đối chiếu các mã này trước khi nhập lại tệp cũ.

| Cần dùng | Đường dẫn tính từ `work` |
|---|---|
| Danh sách 30 tuyến | `data/processed/current_selection/selected_routes.csv` |
| Bản đồ QGIS | `data/processed/selected_routes_30.gpkg` và `data/processed/candidate_routes_abc.gpkg` |
| Bản đồ tương tác | `maps/routes/30_tuyen_LEZ2030.html` và `maps/routes/360_tuyen_LEZ2030.html` |
| Lịch dự kiến | `data/processed/current_survey/trip_schedule_template.csv` |
| Phiếu xác minh 30 tuyến | `data/processed/current_survey/survey_checklist.csv` |
| Danh sách 360 ứng viên, gồm 330 dự phòng | `data/processed/current_survey/route_registry.csv` |
| Chỉ đường, 30 vết dự kiến | `maps/route_instructions/index.html` và `maps/route_instructions/gpx_30_routes.zip` |
| Lộ trình 3 chặng kèm đường nối, nếu đã có tài liệu N360 | `maps/survey/N360/Vet_GPX_N360.zip` |
| Hành lang đối chiếu GPS | `data/processed/current_trip_corridors/corridors.json` |
| Dữ liệu đo thực | `data/measurements/incoming/trips.csv` và `data/measurements/incoming/gps_points.csv` |

**360 ứng viên và 360 lượt dự kiến là hai đại lượng khác nhau.** Mỗi tuyến chọn có 3 khung giờ × 2 loại ngày × 2 lượt. Tổng cộng 180 tổ hợp và 360 dòng lịch. Lịch đang ở trạng thái đề xuất. GPX chỉ phục vụ chuẩn bị, tách riêng khỏi dữ liệu đo thực.

## Cách kiểm tra và đối chứng

Danh sách, thứ tự cung đường và D của phương án đã chốt nằm trong `approved_selection` tại `config/selection_30.json`. Mã băm của 360 hành trình nằm trong `config/sampling_abc.json`. Nếu thay đổi dữ liệu làm sai lệch kết quả, quy trình dừng để xem xét. Dữ liệu đo và bộ đối chứng được giữ riêng.

- [Notebook 10](../../notebooks/10_random_baseline.ipynb) bốc 1.000 bộ từ N360. [Notebook 11](../../notebooks/11_random_comparison_plots.ipynb) dùng `SOURCE="auto"` hoặc `"published"` cho N360, `"published_n60"` cho N60.
- [Notebook 12](../../notebooks/12_selection_benchmarks.ipynb) chạy M1–M5 trên N360. [Notebook 14](../../notebooks/14_pool_size_comparison.ipynb) giữ riêng thí nghiệm N60–N150. Kịch bản Vành đai 1 dùng bộ 60 tham chiếu với ranh giới riêng.
- Cấu hình N60 ở `config/baselines/N60`. Báo cáo và bản đồ lưu tại máy ở `reports/baselines/N60` và `maps/baselines/N60`. Đọc [kết quả N60](../results/M0_2026_11_02.md) và [kết quả N360](../results/M0_N360.md) khi chưa có dữ liệu GIS tại máy.
- Từ Terminal trong `work`, sau notebook 09, 10 và 12, chạy lệnh dưới đây để kiểm tra lại toàn bộ. Bỏ `--comparisons` nếu mới chạy notebook 09.

```bash
PYTHONPATH=scripts python3 -m lez.verify_campaign --comparisons
```

## Phần cần xác minh

Tại lần kiểm tra, dự án có 0 chuyến và 0 điểm GPS thực. G1, G4–G6 và C6 vẫn cần bằng chứng thực địa. C6 dùng giả định trung tính để lựa chọn sơ bộ. [A×RC1](A_RC1_LIMITATION.md) chưa có đoạn đủ điều kiện sinh tuyến. Lớp ranh giới dùng để nghiên cứu vẫn chờ xác minh GIS chính thức.

Ưu tiên kiểm tra biển báo và chiều lưu thông tại các đoạn dưới đây. Mạng của dự án xét ngoại lệ cho xe máy trong OSM, còn cách xử lý mặc định của OSMnx cho kết quả khác. Đây là danh sách cần xác minh tại chỗ. Xem [đối chiếu OSMnx](OSMNX_AUDIT.md).

| Mã tuyến | Đường có đoạn cần kiểm tra, theo thứ tự gặp | Tổng chiều dài cần kiểm tra (m) |
| --- | --- | ---: |
| A29 | Phố Hàng Bông, Phố Hàng Hòm, Phố Hàng Mành | 233,01 |
| A33 | Phố Hàng Da, Phố Hà Trung | 272,01 |
| A36 | Phố Chân Cầm | 134,83 |
| A72 | Phố Hàng Mành | 41,85 |
| A100 | Phố Hàng Bông, Phố Hàng Gai, Phố Tố Tịch | 321,27 |
| A103 | Phố Hàng Vải | 187,04 |
| B102 | Phố Vũ Xuân Thiều | 471,45 |
| C118 | Đường Song Hành Cao Tốc Pháp Vân - Cầu Giẽ | 1038,30 |

Hàng Bông có đoạn chung giữa A29 và A100. Hàng Mành có đoạn chung giữa A29 và A72. C118 cần kiểm tra đường song hành. Danh sách trên chỉ nêu phần cần kiểm tra, còn lộ trình đầy đủ nằm trong `maps/route_instructions/route_arcs.csv`.
