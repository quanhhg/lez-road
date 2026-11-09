# Kịch bản lấy mẫu theo Vành đai 1 Hà Nội

## Ranh giới và căn cứ

A là phạm vi thí điểm LEZ 2027, gồm Khu vực 1, 2 và 3 ở Hoàn Kiếm và Cửa Nam. B là phần Vành đai 1 còn lại sau khi tách A. C là phần Hà Nội nằm ngoài Vành đai 1. Trên bản đồ, lớp Vành đai 1 đầy đủ thể hiện A cộng B. Lớp LEZ 2030 phục vụ đối chiếu riêng.

Hà Nội đã công bố đề án và bản đồ đính kèm Quyết định 3273/QĐ-UBND. `official_policy_published=true` phản ánh việc công bố. `official_gis_verified=false` phản ánh trạng thái của đa giác dùng trong phép cắt mạng. Đa giác đó là hình học kỹ thuật dựng từ trục đường OSM, với các đoạn nối và dải bất định được ghi lại. Bản đồ trong phụ lục đã công bố là ảnh. Diện tích tham chiếu của đề án là 3,6 km² cho phạm vi 2027 và 26,07 km² cho Vành đai 1. [Công bố của Sở](https://sonnmt.hanoi.gov.vn/index.php/tin-t-c/moi-tru-ng/21856-ha-n-i-cong-b-d-an-vung-phat-th-i-th-p-trong-vanh-dai-1-thanh-ph-ha-n-i-thi-di-m-t-ngay-01-7-2027) · [Phụ lục bản đồ](https://sonnmt.hanoi.gov.vn/images/Ph%20lc%203237.pdf) · [Báo cáo đề án](https://sonnmt.hanoi.gov.vn/images/BC%20%20n.pdf)

## Thuật toán và giả định

- Sinh 60 tuyến, mỗi vùng 20 tuyến, trên mạng OSM chốt ngày 01/10/2026. Mạng được cắt lại theo A/B/C trước khi sinh tuyến. Giữ cách tìm đường ba điểm neo, quy tắc chiều dài, độ thuần mục tiêu, chiều đi, hạn chế rẽ và trùng hành lang.
- Chọn 30 tuyến gồm 10 A, 8 B và 12 C. Giữ bộ C1–C7 và trọng số 25/15/15/15/10/10/10, cùng cách chọn nhiều khởi đầu và hoán đổi. C6 giữ giả định trước khảo sát. `group` là trong/ngoài Vành đai 1. `lez2030_group` là kết quả so riêng với đa giác đối chiếu năm 2030, có thể là `crossing`.
- Khi xét A × RC1, giả định bỏ các hạn chế theo giờ của LEZ và mọi xe máy đều đáp ứng chuẩn khí thải. Mạng nguồn chưa dùng hai điều kiện này. Phép thử giữ quyền đi theo dữ liệu nguồn, chiều đi, rẽ, yêu cầu thuần A và dải bất định ranh giới. Khả năng lưu thông thực tế vẫn cần chứng cứ cho loại xe và ngày khảo sát.
- Bản đồ dùng hình học OSM. Liên kết Google Maps mở các điểm neo trong một trang riêng để rà soát. Lần chạy này có 0 yêu cầu Routes API. [Cách dùng liên kết Google Maps](https://developers.google.com/maps/documentation/urls/get-started) · [Phạm vi hạn chế của Maps Platform](https://cloud.google.com/maps-platform/terms/maps-prohibited-territories)

## Chạy trong thư mục work

Dùng Terminal và Python 3 khi runtime PyQGIS của dự án đã đăng ký.

```bash
python3 scripts/lez/ring1_scenario.py
```

Kết quả lưu dưới `work/data/processed/ring1_scenario`. Các đường dẫn bắt đầu bằng `work/` trong báo cáo kịch bản được giải quyết từ thư mục kết quả kịch bản. Dùng `--output-dir` để chọn một thư mục trống riêng khi đổi đầu vào. Kết quả của thiết kế LEZ 2030 cũ vẫn có thể mở từ báo cáo chính của dự án.

## Kết quả của lượt chạy đã kiểm tra

| Hạng mục | Kết quả |
|---|---|
| Phân vùng | A 3,489 km², B 22,415 km², toàn Vành đai 1 25,904 km². A cộng B trùng phạm vi Vành đai 1 của mô hình. |
| Bộ 60 | 20 A, 20 B, 20 C. Giữ nguyên 20 lộ trình A theo chuỗi cung có hướng. 40 lộ trình B/C được sinh mới. |
| Bộ 30 | 10 A, 8 B, 12 C. Giữ 10 lộ trình A của bộ cũ. Thay 20 lộ trình B/C. |
| Đối chiếu LEZ 2030 của bộ 30 | 18 tuyến nằm trong đa giác, 4 tuyến cắt qua và 8 tuyến nằm ngoài toàn bộ. Các tuyến cắt qua gồm C08, C09, C10, C15. |
| Cơ cấu và độ phủ | 11/12 ô đại diện. Độ phủ RC theo chiều dài vật lý duy nhất 205,605 km, tương đương 0,9168% của mạng RC. Trùng hành lang tối đa 59,67%. |
| A × RC1 | 5,707 km chiều dài RC1 giao A, 0 m đủ định tuyến nguyên đoạn sau kiểm tra hình học. Ba phần vượt ranh giới A, 105 phần thuần A giao dải bất định. |

Mã tuyến có thể trùng với bộ cũ dù lộ trình đã đổi. So các chuỗi cung trong `route_comparison.csv` để nhận diện tuyến giữ nguyên. Chỉ số D của lượt này là 0,403657 và được tính trên các ô của phân vùng Vành đai 1. D của bộ cũ dựa trên phân vùng LEZ 2030, nên hai số phản ánh các cơ cấu tham chiếu khác nhau.

Mở `ring1_map.html` để chuyển giữa 60 ứng viên và 30 tuyến chọn, bật lớp KV1/KV2, phạm vi A, Vành đai 1 hoặc LEZ 2030. KV1 và KV2 là các đường bao lồng nhau dựng theo mô tả đường phố và điểm nối OSM. Phạm vi A dùng đường bao ngoài KV3. Các lớp KV1/KV2 phục vụ đối chiếu trực quan. Bản đồ ghi nguồn OpenStreetMap theo ODbL.

Mở `scenario_report.json` để tra các thư mục kết quả. `route_comparison.csv` ghi 120 dòng đối chiếu của hai bộ ứng viên. `pilot_subzones_report.json` ghi đường phố, điểm nối, sai khác diện tích và nguồn của lớp KV.
