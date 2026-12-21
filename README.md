# 나만의 유튜브 다운로더 ✨ (Record Tuner)

설치 없이 단일 실행 파일(`youtube_downloader.exe`) 하나로 바로 쓰는 유튜브 다운로더입니다.

## 주요 기능
- **✨ 1080p (FHD)** / **📺 720p (기본)** MP4 다운로드
- **📊 구형 PPT용 (호환 MP4)**: 구형 노트북·파워포인트에서도 코덱 오류 없이 재생되도록 **H.264(`avc1`) + `yuv420p` + AAC + `faststart`** 규격으로 최적화해 `영상제목_구형PPT용.mp4`로 저장합니다.
  - 유튜브에 이미 호환 코덱이 있으면 빠른 복사(`faststart`)만 수행해 순식간에 끝납니다.
  - 비호환 코덱(VP9/AV1 등)으로 받아지면 내장 `ffmpeg`가 자동으로 호환 형식으로 변환합니다.
- **🎵 MP3 오디오** (192kbps) 추출
- **🔄 GitHub Releases 업데이트 알림**: 프로그램 실행 시 백그라운드에서 최신 버전을 확인하고, 새 버전이 있으면 안내 창과 함께 다운로드 페이지를 열어줍니다. 하단의 **🔄 업데이트 확인** 버튼으로 언제든 수동 확인도 가능합니다.

## 다운로드 방법
1. 오른쪽 **Releases** 메뉴에서 최신 버전을 클릭합니다.
2. 첨부된 `youtube_downloader.exe`를 내려받아 바로 실행합니다.

## 새 버전 배포 방법 (개발자용)
1. `youtube_downloader.py` 맨 위의 `APP_VERSION` 값을 올립니다. (예: `"1.2.0"` → `"1.3.0"`)
2. PyInstaller로 새 `youtube_downloader.exe`를 빌드합니다.
3. GitHub 저장소 → **Releases** → **Draft a new release**에서 태그를 `v1.3.0`으로 만들고 새 `youtube_downloader.exe`를 첨부해 **Publish release**합니다.
4. 이제 기존 버전(`v1.2.0`)을 실행하는 모든 사용자에게 자동으로 업데이트 알림이 뜹니다!

## 다른 프로그램에 업데이트 알림 붙이기
`updater.py` 파일 하나만 다른 프로젝트 폴더에 복사한 뒤 아래 두 줄만 넣으면 됩니다.

```python
from updater import check_for_updates_async
root.after(1200, lambda: check_for_updates_async(root, "ygywam/저장소이름", "1.0.0"))
```
