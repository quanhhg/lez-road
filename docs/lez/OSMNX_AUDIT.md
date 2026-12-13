# Đối chứng mạng xe máy Hà Nội bằng OSMnx

**Ngày chạy 14/12/2026.** Dữ liệu là bản chụp OSM ngày 01/10/2026 lúc 00:00 UTC từ 183 ô của `work`. OSMnx 2.1.1 đọc bản chuyển đổi XML từ chỉ mục đã xác minh mã SHA-256. Hình học đối chiếu theo EPSG:3405. Kết quả được lưu trong `work/reports/osmnx`.

## Mạng đường và bộ tuyến

| Hạng mục | Kết quả |
| --- | --- |
| Đối tượng OSM có thẻ `highway` | 254.379 đối tượng, xử lý trong 22 lô |
| Đoạn vật lý của mạng dự án | 567.934 đoạn. Các cặp nút nguồn, thứ tự và chiều dài khớp trong ngưỡng 0,02 m |
| Hướng lưu thông | 427 đối tượng có khác biệt giữa OSMnx mặc định và quy tắc dự án. Trong đó, 423 dùng thẻ một chiều theo loại xe, 2 dùng quyền đi theo hướng và 2 khác ở quy ước chiều mặc định của đường cao tốc hoặc nhánh nối |
| Hướng riêng cho xe máy | 1.450 cung đang dùng được theo mô hình xe máy vắng trong hướng của OSMnx mặc định. Chênh lệch xuất hiện trên 8/30 tuyến N360 và 6/30 tuyến Vành đai 1 |
| Chuỗi cung của ứng viên | 360/360 ứng viên N360 và 60/60 ứng viên đối chứng Vành đai 1 khớp thứ tự phần đường, chiều dài và quy tắc rẽ đã triển khai của mạng xe máy |

Phép so sánh đối chiếu theo mã đường OSM và cặp nút kề nhau có thứ tự. Một đoạn của dự án có thể gồm nhiều cặp nút. Các lô OSMnx giữ nguyên nút, cung song song và thành phần rời. Quy tắc rẽ được kiểm riêng bằng mạng xe máy của dự án. [Tài liệu OSMnx về `graph_from_xml`](https://osmnx.readthedocs.io/en/stable/user-reference.html#osmnx.graph.graph_from_xml).

Có 8 tuyến N360 cần lưu ý khi xác minh chiều lưu thông, gồm A29, A33, A36, A72, A100, A103, B102 và C118. Khác biệt với hướng mặc định chỉ là dấu hiệu cần kiểm tra tại chỗ.

## A×RC1 và các điểm cần xác minh

- Lớp mạng trước khi lọc có **109 phần RC1 giao vùng A, dài 5.731,74 m** tính riêng phần giao với A. Mẫu số tham chiếu đã công bố dùng **108 phần qua bước kiểm tra mạng cơ sở, dài 5.707,46 m**. Phần bổ sung dài 24,28 m trên Trần Khánh Dư, mã `w11005894:0:1:p0`, có quan hệ cấm quay đầu `9887790` thiếu thành viên `to`.
- Cả 109 phần giao dải bất định ở hai kịch bản. Bước lọc theo ranh giới và dải bất định cho **0 m A×RC1 đủ điều kiện sinh tuyến**. A17 không thuộc bộ 30 N360.
- Trong 12 phần thiếu tên OSM, 10 phần có đường RC1 cùng tầng, có tên và nối trực tiếp ở ít nhất một đầu. Bốn phần có Trần Quang Khải ở cả hai đầu. Cột `street_osm` giữ tên nguồn. Các cột `same_level_named_neighbors` và `names_at_both_ends` cung cấp ngữ cảnh để nhận diện khi khảo sát.
- Đã định vị 121 nút có thẻ cao độ hoặc cấu trúc cầu, hầm mâu thuẫn giữa các đường nối, và lập danh sách 212 quan hệ rẽ cần rà soát. Trong 119 quan hệ có đoạn `via`, 102 có một chuỗi nút có hướng khi xét riêng phần `via` đơn. Các trường hợp còn lại gồm 14 quan hệ có thành viên phức tạp, 1 quan hệ thiếu hướng vào hoặc ra phù hợp, và 2 quan hệ thiếu đường đi có hướng qua `via`. Đây là sàng lọc theo hình học và thẻ. Việc áp dụng hạn chế rẽ nhiều đoạn cần xét chuỗi cung đã đi qua.
- Có một lỗi ghép vị trí đoạn cắt ranh giới đã được ghi nhận ở `w570602933:4:60`. Đoạn mang thẻ `highway=path` và bị loại theo bộ lọc xe máy.

## Đối chứng tốc độ theo loại xe

Chế độ `motorcycle_osm_first` ưu tiên số ghi ở `maxspeed:motorcycle`, rồi dùng nguồn thông thường khi thẻ riêng vắng. Giá trị thiếu hoặc không đọc được giữ trạng thái chưa biết ở cột thô. Giá trị ước tính phục vụ tính điểm được lưu riêng. [Quy ước tốc độ OSM](https://wiki.openstreetmap.org/wiki/Key:maxspeed).

Để dùng chế độ này khi sinh một gói chọn tuyến mới, đặt `"maxspeed_source": "motorcycle_osm_first"` trong `config/selection_30.json` của kịch bản đang chạy. Kịch bản Vành đai 1 dùng cấu hình trong thư mục riêng của kịch bản.

| Kịch bản | Ứng viên được hiệu chỉnh | Tốc độ giới hạn trung bình theo phần có giá trị | D trước và sau | Tuyến thay đổi trong bộ 30 |
| --- | --- | ---: | ---: | ---: |
| LEZ 2030 | B03 | 54,37 → 53,14 km/h | 0,082954 → 0,082954 | 0 |
| LEZ 2030 | B25 | 56,54 → 56,23 km/h | 0,082954 → 0,082954 | 0 |
| LEZ 2030 | B38 | 48,05 → 47,99 km/h | 0,082954 → 0,082954 | 0 |
| LEZ 2030 | B46 | 57,16 → 57,07 km/h | 0,082954 → 0,082954 | 0 |
| LEZ 2030 | B82 | 55,06 → 54,19 km/h | 0,082954 → 0,082954 | 0 |
| LEZ 2030 | C28 | 50,00 → 52,00 km/h | 0,082954 → 0,082954 | 0 |
| Vành đai 1 | C05 | 58,92 → 58,84 km/h | 0,403657 → 0,403657 | 0 |
| Vành đai 1 | C11 | 55,74 → 55,12 km/h | 0,403657 → 0,403657 | 0 |

Cả 6 tuyến thay đổi ở N360 đều thuộc nhóm dự phòng. Hai tuyến ở kịch bản Vành đai 1 cũng thuộc nhóm dự phòng. Kết quả vẫn giữ nguyên 30 mã khi dùng thẻ tốc độ riêng cho xe máy, cùng hạn ngạch A10/B8/C12 và trọng số gốc.

| Kịch bản | Bộ 30 thiếu số làn | Bộ 30 thiếu tốc độ giới hạn dạng số |
| --- | ---: | ---: |
| LEZ 2030 | 87,04% | 88,42% |
| Vành đai 1 | 60,78% | 67,24% |

Mẫu số là tổng chiều dài các lượt đi qua đoạn trong từng bộ 30. Đoạn đi lại được tính theo từng lượt. G1, G4–G6 và C6 chờ bằng chứng khảo sát. Sổ theo dõi hiện có 0 chuyến, 0 điểm GPS và 0 quan sát thực địa hợp lệ.

## Mở kết quả và chạy lại

Mở `work/reports/osmnx/kiem_tra_osmnx.gpkg` trong QGIS. Lớp `A_RC1_doi_chieu` vẽ phần đường nguyên vẹn và có cột chiều dài giao vùng A. Lớp `nut_khac_cao_do` đánh dấu nút cần xem lại. Lớp `han_che_re_can_kiem_tra` lưu vị trí đại diện theo nút `via` hoặc nút trên đoạn `via`. Có 211/212 quan hệ định vị được. Bản ghi còn lại có trong `han_che_re_can_kiem_tra.csv`.

Mở Terminal tại thư mục `work`. Cần chỉ mục, mạng xe máy và bộ N360 và đối chứng 60 tuyến Vành đai 1 đã có kết quả kiểm tra nguồn. Dùng môi trường Python thường riêng cho bước đối chứng.

```bash
python3 -m venv /tmp/lez-osmnx
/tmp/lez-osmnx/bin/python -m pip install 'osmnx==2.1.1' 'pyogrio==0.13.0'
/tmp/lez-osmnx/bin/python scripts/lez/audit_osmnx.py --work . --output reports/osmnx
/tmp/lez-osmnx/bin/python scripts/lez/compare_speed_tags.py --work . --output reports/osmnx
```

`audit_report.json` ghi số liệu và mã băm đầu vào. `kiem_tra_tuyen.csv` lưu kết quả từng ứng viên. `doi_chieu_chieu_di.csv` ghi lý do khác hướng. `doi_chieu_toc_do.csv` và `doan_co_toc_do_xe_may.csv` lưu kết quả trước và sau theo tuyến và cung. Nguồn hình học và thuộc tính là [© OpenStreetMap contributors](https://www.openstreetmap.org/copyright).
