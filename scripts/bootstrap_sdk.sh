#!/usr/bin/env bash
# Installs into an isolated user prefix; never overwrites /opt or another SDK.
set -euo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
export PS5_PAYLOAD_SDK="${PS5_PAYLOAD_SDK:-${HOME}/.cache/prosperotube/sdk}"
for command in git python3 llvm-config clang ld.lld wget unzip cmake make; do
    command -v "$command" >/dev/null || { echo "Missing host dependency: $command" >&2; exit 2; }
done
bash "$root/scripts/restore_submodules.sh"
if [[ ! -f "$PS5_PAYLOAD_SDK/bin/prospero-clang" ]]; then
    PS5_SDK_VERSION=v0.42 bash "$root/third_party/evo/scripts/install-sdk-image.sh"
fi
if [[ ! -f "$PS5_PAYLOAD_SDK/EVO_PACBREW_VERSION" ]]; then
    PACBREW_VERSION=v0.39 bash "$root/third_party/evo/scripts/install-pacbrew-image.sh"
fi
# The public SDK stops at firmware 13.60. Add ElNino firmware 14.00-14.42 kernel
# offsets and rebuild crt1.o so payloads resolve kernel addresses there. Idempotent.
python3 "$root/scripts/elnino_fw_patch.py" "$PS5_PAYLOAD_SDK"
echo "SDK ready at $PS5_PAYLOAD_SDK. Run bash scripts/build_ps5.sh."
