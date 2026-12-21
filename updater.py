"""GitHub Releases 기반 1단계 업데이트 알림 모듈.

다른 파이썬(Tkinter) 프로그램에서도 이 파일 하나만 복사한 뒤
`check_for_updates_async(root, "계정명/저장소명", APP_VERSION)` 한 줄로
자동 업데이트 알림 기능을 붙일 수 있습니다.
"""

import re
import threading
import webbrowser
from tkinter import messagebox

import requests
import urllib3


def parse_version(version_str):
    """'v1.10.2' 같은 버전 문자열을 비교 가능한 숫자 튜플 (1, 10, 2)로 변환."""
    cleaned = str(version_str or "").strip().lstrip("vV")
    nums = [int(n) for n in re.findall(r"\d+", cleaned)]
    return tuple(nums) if nums else (0,)


def fetch_latest_release(repo, timeout=5):
    """GitHub Releases의 최신 배포 정보를 조회해 딕셔너리로 반환. 실패 시 None."""
    url = f"https://api.github.com/repos/{repo}/releases/latest"
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "YouTubeDownloader-Updater",
    }

    try:
        try:
            resp = requests.get(url, headers=headers, timeout=timeout, verify=True)
        except requests.exceptions.SSLError:
            # 학교·기관망(SSL 검사 프록시 환경) 대비 fallback
            urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
            resp = requests.get(url, headers=headers, timeout=timeout, verify=False)

        if resp.status_code != 200:
            return None

        data = resp.json()
        tag_name = str(data.get("tag_name") or "").strip()
        if not tag_name:
            return None

        html_url = str(data.get("html_url") or f"https://github.com/{repo}/releases")
        download_url = html_url
        for asset in data.get("assets") or []:
            asset_name = str(asset.get("name") or "").lower()
            if asset_name.endswith(".exe"):
                download_url = str(asset.get("browser_download_url") or html_url)
                break

        return {
            "tag_name": tag_name,
            "version": tag_name.lstrip("vV"),
            "name": str(data.get("name") or tag_name),
            "body": str(data.get("body") or "").strip(),
            "html_url": html_url,
            "download_url": download_url,
        }
    except Exception:
        return None


def check_update(repo, current_version, timeout=5):
    """서버 최신 버전이 현재 버전보다 높으면 릴리즈 정보 딕셔너리 반환, 아니면 None."""
    latest = fetch_latest_release(repo, timeout=timeout)
    if not latest:
        return None
    if parse_version(latest["version"]) > parse_version(current_version):
        return latest
    return None


def check_for_updates_async(root, repo, current_version, manual=False, timeout=5):
    """GUI 멈춤 없이 백그라운드에서 업데이트를 확인하고, 새 버전이 있으면 알림창 표시."""

    def _worker():
        latest = fetch_latest_release(repo, timeout=timeout)

        def _notify():
            if latest is None:
                if manual:
                    messagebox.showwarning(
                        "업데이트 확인",
                        "업데이트 정보를 불러오지 못했습니다.\n인터넷 연결 상태를 확인해주세요.",
                    )
                return

            if parse_version(latest["version"]) > parse_version(current_version):
                notes = latest["body"]
                if len(notes) > 250:
                    notes = notes[:250].rstrip() + "..."
                note_block = f"\n\n[변경 내용]\n{notes}" if notes else ""
                prompt = (
                    f"새 버전(v{latest['version']})이 출시되었습니다!\n"
                    f"현재 버전: v{current_version}"
                    f"{note_block}\n\n"
                    "GitHub 다운로드 페이지를 열어 최신 파일을 받으시겠습니까?"
                )
                if messagebox.askyesno("새 버전 업데이트 안내 ✨", prompt):
                    webbrowser.open(latest["html_url"])
            elif manual:
                messagebox.showinfo(
                    "업데이트 확인",
                    f"현재 최신 버전(v{current_version})을 사용 중입니다! ✅",
                )

        if root is not None:
            try:
                root.after(0, _notify)
            except Exception:
                pass

    threading.Thread(target=_worker, daemon=True).start()
