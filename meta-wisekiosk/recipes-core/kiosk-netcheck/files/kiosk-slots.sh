# shellcheck shell=sh
# Slot health, the proof that a slot's image has reached the network, and the recovery-restart count,
# sourced by kiosk-netcheck and kiosk-wifi-reload.

PROOF_DIR=/data/kiosk-netcheck

# Read RAUC's slot status into the shell. Returns non-zero, with the variables
# untouched, when the read fails.
read_rauc() {
    rauc_out=$(rauc status --detailed --output-format=shell) || return 1
    eval "$rauc_out"
}

# Whether slot $1's image, with bundle hash $2, has reached the network.
proven() {
    [ -n "$2" ] && [ -r "$PROOF_DIR/reached.$1" ] && [ "$(cat "$PROOF_DIR/reached.$1")" = "$2" ]
}

# Record that slot $1's image, with bundle hash $2, has reached the network. A slot with no
# bundle hash is never proven, so nothing is written for it.
record_reached() {
    [ -n "$2" ] || return 0
    mkdir -p "$PROOF_DIR" && printf '%s\n' "$2" > "$PROOF_DIR/reached.$1"
}

# Set booted_name, booted_hash, booted_status, fallback and fallback_hash from the slots
# read_rauc gave. The fallback is a good slot other than the booted one.
find_slots() {
    # shellcheck disable=SC2034 # read by the sourcing script
    booted_name='' booted_hash='' booted_status='' fallback='' fallback_hash=''
    for i in $RAUC_SLOTS; do
        # Cleared per slot so a slot missing a field cannot inherit the last one's.
        state='' status='' bootname='' hash=''
        eval "state=\${RAUC_SLOT_STATE_$i:-}"
        eval "status=\${RAUC_SLOT_BOOT_STATUS_$i:-}"
        eval "bootname=\${RAUC_SLOT_BOOTNAME_$i:-}"
        eval "hash=\${RAUC_SLOT_STATUS_BUNDLE_HASH_$i:-}"
        if [ "$state" = "booted" ]; then
            # shellcheck disable=SC2034 # read by the sourcing script
            booted_name=$bootname booted_hash=$hash booted_status=$status
        elif [ "$status" = "good" ]; then
            # shellcheck disable=SC2034 # read by the sourcing script
            fallback=$bootname fallback_hash=$hash
        fi
    done
}

# Succeed when RAUC lists at least one slot, at least one is good, and every listed slot's
# image has reached the network. Needs read_rauc first.
all_slots_proven() {
    any_good=''
    for i in $RAUC_SLOTS; do
        status='' bootname='' hash=''
        eval "status=\${RAUC_SLOT_BOOT_STATUS_$i:-}"
        eval "bootname=\${RAUC_SLOT_BOOTNAME_$i:-}"
        eval "hash=\${RAUC_SLOT_STATUS_BUNDLE_HASH_$i:-}"
        proven "$bootname" "$hash" || return 1
        [ "$status" = "good" ] && any_good=1
    done
    [ -n "$any_good" ]
}

# Print the count of recovery restarts since the board last reached its LAN: 0 when there is no
# file, an error when the file cannot be read or is not a number.
restart_count() {
    [ -e "$PROOF_DIR/wifi-restarts" ] || { echo 0; return 0; }
    restarts=$(cat "$PROOF_DIR/wifi-restarts") || return 1
    case $restarts in
        '' | *[!0-9]*) return 1 ;;
    esac
    echo "$restarts"
}

# Add one to the count.
count_restart() {
    restarts=$(restart_count) || return 1
    mkdir -p "$PROOF_DIR" && printf '%s\n' $((restarts + 1)) > "$PROOF_DIR/wifi-restarts"
}

clear_restarts() {
    rm -f "$PROOF_DIR/wifi-restarts"
}
