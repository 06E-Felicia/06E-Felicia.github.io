#!/bin/zsh
cd -- "${0:A:h}/../.." || exit 1

start_radar() {
  if ! command -v python3 >/dev/null 2>&1; then
    print '未找到 Python 3。安装后重新打开本启动器。'
    return 1
  fi

  local radar_requirements="auto_update/requirements-radar.txt"
  local radar_env="${RADAR_NOWCAST_CACHE:-$HOME/Library/Caches/ShenzhongWeather/radar-python}"
  if ! "$radar_env/bin/python" -B -c 'import numpy, scipy, PIL' 2>/dev/null ||
     ! /usr/bin/cmp -s "$radar_requirements" "$radar_env/requirements-radar.txt"; then
    print '正在准备本地雷达分析依赖…'
    python3 -m venv "$radar_env" &&
      "$radar_env/bin/python" -m pip --disable-pip-version-check install --no-cache-dir -r "$radar_requirements" &&
      cp -- "$radar_requirements" "$radar_env/requirements-radar.txt" || return 1
  fi

  "$radar_env/bin/python" -B development/scripts/local_radar_nowcast.py --open "$@"
}

start_radar "$@"
if (( $? != 0 )); then
  print '本地雷达预警启动失败，请查看上方错误信息。'
  if [[ -t 0 ]]; then read -r '?按回车关闭…'; fi
  exit 1
fi
