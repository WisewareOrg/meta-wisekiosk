# shellcheck shell=sh
# Slot health and the proof that a slot's image has reached the network, sourced by kiosk-netcheck.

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
