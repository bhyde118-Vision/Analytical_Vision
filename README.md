# Analytical Vision v2

Analytical Vision v2 is a modular, offline-first venue intelligence platform for:

- Occupancy counting
- Area-based tracking
- Incident reporting
- Hotlist management
- Camera health monitoring
- Backups and exports
- Manager Station desktop control
- Streamlit mobile/operations access

## Status
Foundation build in progress.

## Main entry point
`run.py`

## Key folders
- `config/` - protected bootstrap configuration
- `app/` - application source code
- `assets/` - models, icons, maps, credentials
- `data/` - database, exports, backups, uploads
- `logs/` - runtime logs

## Customer/local file placement
- YOLO model: `assets/models/yolov8n.pt`
- ByteTrack config: `assets/models/bytetrack.yaml`
- Google creds: `assets/creds/creds.json`
- Icon: `assets/icons/Vision.ico`
- Logo: `assets/icons/VisionLogo.png`
- Demo/test video: `assets/demo/test_corridor.mp4`
- Floor maps: `assets/maps/`