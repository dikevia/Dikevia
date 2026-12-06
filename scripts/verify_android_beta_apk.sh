#!/usr/bin/env bash
# Verify a distributable beta has the intended Android identity and pinned signer.
set -euo pipefail

apk="${1:?APK required}"
package="${2:?applicationId required}"
expected="${3:?certificate SHA-256 required}"
apksigner="${4:?apksigner path required}"
aapt2="${5:?aapt2 path required}"

expected="${expected//:/}"
if [[ ! "$expected" =~ ^[[:xdigit:]]{64}$ ]]; then
    echo "Expected Android certificate SHA-256 is invalid." >&2
    exit 1
fi

test -s "$apk"
badging="$("$aapt2" dump badging "$apk")"
if [[ "$badging" != "package: name='$package'"* ]]; then
    echo "Unexpected Android applicationId for $apk." >&2
    exit 1
fi

# Verify the merged manifest, not only the source manifest.
permissions="$("$aapt2" dump permissions "$apk")"
if [[ "$package" == "fr.dikevia.commercial.beta" ]]; then
    if ! grep -Fq "name='com.termux.permission.RUN_COMMAND'" <<< "$permissions"; then
        echo "The standard beta lacks the Termux permission in its merged manifest." >&2
        exit 1
    fi
elif grep -Fq "name='com.termux.permission.RUN_COMMAND'" <<< "$permissions"; then
    echo "Unexpected Termux permission outside the standard beta." >&2
    exit 1
fi

verification="$("$apksigner" verify --print-certs "$apk")"
# Build-tools releases report either numbered signers or signing-scheme labels.
mapfile -t signers < <(awk '
    /^(Signer #[0-9]+|V[123][0-9.]* Signer):? certificate SHA-256 digest:/ {print tolower($NF)}
' <<< "$verification" | sort -u)
if [[ ${#signers[@]} -ne 1 || "${signers[0],,}" != "${expected,,}" ]]; then
    echo "Android signing certificate differs from the pinned certificate for $apk." >&2
    exit 1
fi
