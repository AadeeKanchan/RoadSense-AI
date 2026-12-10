# RoadSense AI — Dataset & Model Training Guide

RoadSense AI does **not** ship pretrained road-damage weights or fabricate detections using generic COCO weights. To enable automated YOLOv8 inference, supply trained road-damage `.pt` weights inside `backend/model_weights/`.

## Recommended Public Datasets

1. **RDD2022 (Road Damage Dataset 2022)**
   - Classes typically include:
     - `D00`: Longitudinal Crack
     - `D10`: Transverse Crack
     - `D20`: Alligator Cracking
     - `D40`: Pothole
2. **Roboflow / Kaggle Pothole Detection Datasets**
   - Export in **YOLOv8 PyTorch** format (`images/` + `labels/` + `data.yaml`).

## Training YOLOv8 Locally

1. Place your YOLO-format dataset inside `dataset/rdd_yolo/` with `data.yaml` (see `data.yaml.example`).
2. Run Ultralytics training from the `backend/` environment:
   ```bash
   yolo detect train data=../dataset/rdd_yolo/data.yaml model=yolov8n.pt epochs=50 imgsz=640
   ```
3. Copy the best trained weights into `backend/model_weights/`:
   ```bash
   copy runs\detect\train\weights\best.pt ..\backend\model_weights\roadsense_yolov8.pt
   ```
4. Restart or refresh RoadSense AI. The model status indicator on **AI Detection** and **Settings** will automatically detect `roadsense_yolov8.pt` and read its supported classes directly from `model.names`.
