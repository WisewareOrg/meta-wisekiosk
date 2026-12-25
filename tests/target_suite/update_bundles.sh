#!/bin/bash
# Build the bundles the image-update tests offer, inside the kas container.
#
# The image is merged-usr: /sbin, /bin and /lib are symlinks, so paths here are the /usr ones.
#
# Each is a copy of the candidate's bundle with its rootfs edited, an install-check hook that
# refuses without this run's nonce, and the operator's signature.
#
# Usage: update_bundles.sh <run-dir> <nonce> <stamp> <inspector-env> <candidate>
#   run-dir   receives new-build.raucb, cannot-start.raucb, no-kernel.raucb, no-network.raucb and
#             candidate.hash
#   nonce     the content /tmp/kiosk-update-nonce must hold on the board for the hook to accept
#   stamp     the value the new-build bundle's page carries in its kiosk-test-stamp meta tag
#   inspector-env the VARIABLE=value that turns the browser's remote inspector on
#   candidate the candidate's bundle, the one the board was installed with, a copy inside run-dir
set -euo pipefail

usage="usage: update_bundles.sh <run-dir> <nonce> <stamp> <inspector-env> <candidate>"
run_dir=${1:?$usage}
nonce=${2:?$usage}
stamp=${3:?$usage}
inspector_env=${4:?$usage}
candidate=${5:?$usage}
[ -f "$candidate" ] || { echo "update_bundles.sh: no candidate bundle at $candidate" >&2; exit 1; }

cd "$run_dir"
work=$(mktemp -d "$run_dir/work.XXXXXX")
trap 'rm -rf "$work"' EXIT

bb_var() { sed -n "s/^$1=\"\(.*\)\"$/\1/p" "$2"; }

bitbake -e update-bundle > "$work/bundle-env.txt"
operator_key="$(bb_var RAUC_KEY_FILE "$work/bundle-env.txt")"
operator_cert="$(bb_var RAUC_CERT_FILE "$work/bundle-env.txt")"
keyring="$(bb_var RAUC_KEYRING_FILE "$work/bundle-env.txt")"
: "${operator_key:?}" "${operator_cert:?}" "${keyring:?}"

bitbake rauc-native -c addto_recipe_sysroot
bitbake -e rauc-native > "$work/rauc-env.txt"
rauc_bin="$(bb_var STAGING_BINDIR_NATIVE "$work/rauc-env.txt")"
: "${rauc_bin:?}"

bitbake e2fsprogs-native -c addto_recipe_sysroot
bitbake -e e2fsprogs-native > "$work/e2fsprogs-env.txt"
e2fs_sbin="$(bb_var STAGING_DIR_NATIVE "$work/e2fsprogs-env.txt")$(bb_var base_sbindir_native "$work/e2fsprogs-env.txt")"
: "${e2fs_sbin:?}"
export PATH="$rauc_bin:$e2fs_sbin:$PATH"
for tool in rauc debugfs e2fsck; do
    command -v "$tool" > /dev/null || { echo "update_bundles.sh: no $tool in $rauc_bin or $e2fs_sbin" >&2; exit 1; }
done

eval "$(rauc info --keyring="$keyring" --output-format=shell "$candidate")"
: "${RAUC_MF_HASH:?}"
printf '%s\n' "$RAUC_MF_HASH" > candidate.hash
rauc extract --trust-environment --keyring="$keyring" "$candidate" "$work/extracted"

# The value of a manifest key within a section; empty when absent.
manifest_value() {
    awk -v section="[$1]" -v key="$2" '
        /^\[/ { in_section = ($0 == section); next }
        in_section && index($0, key "=") == 1 { print substr($0, length(key) + 2); exit }
    ' "$work/extracted/manifest.raucm"
}

compatible="$(manifest_value update compatible)"
version="$(manifest_value update version)"
build="$(manifest_value update build)"
rootfs_name="$(manifest_value image.rootfs filename)"
adaptive="$(manifest_value image.rootfs adaptive)"
format="$(manifest_value bundle format)"
rootfs_hooks="$(manifest_value image.rootfs hooks)"
: "${compatible:?}" "${rootfs_name:?}" "${format:?}"

# The names in a directory of an ext4 image, one per line. `ls -p` prints each entry as
# /inode/mode/uid/gid/name/size/, so the name is the sixth field.
dir_names() {
    debugfs -R "ls -p $2" "$1" 2> /dev/null | awk -F/ 'NF > 5 { print $6 }'
}

# Whether `$2` exists in the ext4 image `$1`.
exists() {
    local names
    names="$(dir_names "$1" "$(dirname "$2")")"
    grep -qxF "$(basename "$2")" <<< "$names"
}

# Run the debugfs commands on stdin against the image `$1`. debugfs exits 0 when a command
# fails, so any output beyond its banner, the echoed commands, inode allocations and blank
# lines fails.
edit() {
    debugfs -w -f - "$1" > "$work/debugfs.log" 2>&1 || { cat "$work/debugfs.log" >&2; return 1; }
    if grep -v -E '^(debugfs [0-9.]+ \(|debugfs: |Allocated inode: [0-9]+$|$)' "$work/debugfs.log" \
        > /dev/null; then
        cat "$work/debugfs.log" >&2
        return 1
    fi
}

# Require that `$2` in the image `$1` has uid `$3`, gid `$4` and permission bits `$5`.
require_inode() {
    local fields uid gid mode
    fields="$(debugfs -R "stat $2" "$1" 2> /dev/null)"
    uid="$(sed -n 's/.*User: *\([0-9]*\).*/\1/p' <<< "$fields" | head -n 1)"
    gid="$(sed -n 's/.*Group: *\([0-9]*\).*/\1/p' <<< "$fields" | head -n 1)"
    mode="$(sed -n 's/.*Mode: *\([0-7]*\).*/\1/p' <<< "$fields" | head -n 1)"
    if [ "$uid" != "$3" ] || [ "$gid" != "$4" ] || [ "$((8#${mode:-0}))" != "$((8#$5))" ]; then
        echo "update_bundles.sh: $2 is $uid:$gid $mode, not $3:$4 $5" >&2
        exit 1
    fi
}

# Require that `$2` is gone from the image `$1`.
require_gone() {
    if exists "$1" "$2"; then
        echo "update_bundles.sh: $2 is still in the image" >&2
        exit 1
    fi
}

# Require that `$2` is in the image `$1`.
require_present() {
    if ! exists "$1" "$2"; then
        echo "update_bundles.sh: $2 is not in the image" >&2
        exit 1
    fi
}

stamp_the_page() {
    local image=$1 page=/srv/kiosk/index.html
    require_present "$image" "$page"
    debugfs -R "dump $page $work/index.html" "$image" 2> /dev/null
    sed -i 's|<head>|<head><meta name="kiosk-test-stamp" content="'"$stamp"'">|' "$work/index.html"
    grep -qF "content=\"$stamp\"" "$work/index.html" || {
        echo "update_bundles.sh: the page has no <head> to stamp" >&2
        exit 1
    }
    local fields uid gid mode
    fields="$(debugfs -R "stat $page" "$image" 2> /dev/null)"
    uid="$(sed -n 's/.*User: *\([0-9]*\).*/\1/p' <<< "$fields" | head -n 1)"
    gid="$(sed -n 's/.*Group: *\([0-9]*\).*/\1/p' <<< "$fields" | head -n 1)"
    mode="$(sed -n 's/.*Mode: *\([0-7]*\).*/\1/p' <<< "$fields" | head -n 1)"
    : "${uid:?}" "${gid:?}" "${mode:?}"
    edit "$image" <<EOF
rm $page
write $work/index.html $page
set_inode_field $page uid $uid
set_inode_field $page gid $gid
set_inode_field $page mode $(printf '0%o' $((0100000 | 8#$mode)))
EOF
    debugfs -R "dump $page $work/index.check.html" "$image" 2> /dev/null
    grep -qF "content=\"$stamp\"" "$work/index.check.html" || {
        echo "update_bundles.sh: the stamp did not reach $page in the image" >&2
        exit 1
    }
    require_inode "$image" "$page" "$uid" "$gid" "$mode"
}

turn_the_inspector_on() {
    local image=$1 dir=/etc/systemd/system/kiosk.service.d
    require_present "$image" /etc/systemd/system
    require_gone "$image" "$dir"
    printf '[Service]\nEnvironment=%s\n' "$inspector_env" > "$work/inspector.conf"
    edit "$image" <<EOF
mkdir $dir
write $work/inspector.conf $dir/inspector.conf
set_inode_field $dir uid 0
set_inode_field $dir gid 0
set_inode_field $dir mode 040755
set_inode_field $dir/inspector.conf uid 0
set_inode_field $dir/inspector.conf gid 0
set_inode_field $dir/inspector.conf mode 0100644
EOF
    require_inode "$image" "$dir" 0 0 0755
    require_inode "$image" "$dir/inspector.conf" 0 0 0644
    debugfs -R "dump $dir/inspector.conf $work/inspector.check.conf" "$image" 2> /dev/null
    cmp -s "$work/inspector.conf" "$work/inspector.check.conf" || {
        echo "update_bundles.sh: the drop-in did not reach the image intact" >&2
        exit 1
    }
}

remove_paths() {
    local image=$1 path
    shift
    for path in "$@"; do
        require_present "$image" "$path"
    done
    printf 'rm %s\n' "$@" | edit "$image"
    for path in "$@"; do
        require_gone "$image" "$path"
    done
}

# Remove the name the boot script loads the kernel by.
remove_kernel() {
    local image=$1 name
    for name in Image uImage; do
        if exists "$image" "/boot/$name"; then
            remove_paths "$image" "/boot/$name"
            return
        fi
    done
    echo "update_bundles.sh: no Image or uImage in the image's /boot" >&2
    exit 1
}

remove_firmware() {
    local image=$1 name
    local -a paths=()
    while read -r name; do
        paths+=("/usr/lib/firmware/brcm/$name")
    done < <(dir_names "$image" /usr/lib/firmware/brcm | grep '^brcmfmac')
    if [ "${#paths[@]}" -eq 0 ]; then
        echo "update_bundles.sh: no brcmfmac firmware in the image" >&2
        exit 1
    fi
    remove_paths "$image" "${paths[@]}"
}

# The hook runs in place of RAUC's own compatible check, so it keeps that refusal.
write_hook() {
    local hook=$1
    {
        cat <<EOF
#!/bin/sh
if [ "\$1" = install-check ]; then
    if [ "\$RAUC_MF_COMPATIBLE" != "\$RAUC_SYSTEM_COMPATIBLE" ]; then
        echo "test bundle: compatible mismatch" >&2
        exit 10
    fi
    if [ "\$(cat /tmp/kiosk-update-nonce 2> /dev/null)" != "$nonce" ]; then
        echo "test bundle: no run nonce" >&2
        exit 10
    fi
    exit 0
fi
EOF
        cat "$work/extracted/$(manifest_value hooks filename)"
    } > "$hook"
    chmod 0755 "$hook"
}

write_manifest() {
    local manifest=$1 kind=$2
    {
        echo "[update]"
        echo "compatible=$compatible"
        [ -z "$version" ] || echo "version=$version"
        [ -z "$build" ] || echo "build=$build"
        echo "description=test bundle: $kind"
        echo "[bundle]"
        echo "format=$format"
        echo "[hooks]"
        echo "filename=test-hook.sh"
        echo "hooks=install-check"
        echo "[image.rootfs]"
        echo "filename=$rootfs_name"
        [ -z "$rootfs_hooks" ] || echo "hooks=$rootfs_hooks"
        [ -z "$adaptive" ] || echo "adaptive=$adaptive"
    } > "$manifest"
}

build_bundle() {
    local kind=$1 dir="$work/$1"
    mkdir "$dir"
    cp --sparse=always "$work/extracted/$rootfs_name" "$dir/$rootfs_name"
    case "$kind" in
        new-build)
            stamp_the_page "$dir/$rootfs_name"
            turn_the_inspector_on "$dir/$rootfs_name"
            ;;
        cannot-start)
            remove_paths "$dir/$rootfs_name" /usr/sbin/init /usr/bin/sh
            ;;
        no-kernel)
            remove_kernel "$dir/$rootfs_name"
            ;;
        no-network)
            remove_firmware "$dir/$rootfs_name"
            ;;
    esac
    e2fsck -fn "$dir/$rootfs_name" > "$work/e2fsck.log" 2>&1 || {
        cat "$work/e2fsck.log" >&2
        echo "update_bundles.sh: the edited $kind image does not check clean" >&2
        exit 1
    }
    write_hook "$dir/test-hook.sh"
    write_manifest "$dir/manifest.raucm" "$kind"
    rauc bundle --cert="$operator_cert" --key="$operator_key" "$dir" "$run_dir/$kind.raucb"
    rm -rf "$dir"
}

for kind in new-build cannot-start no-kernel no-network; do
    build_bundle "$kind"
done
