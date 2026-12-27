# Unit test for kiosk-soak-summary.sh's report over a soak log.
#
#   bats meta-wisekiosk/recipes-core/kiosk-soak/kiosk-soak-summary_test.bats
#
# Runs the SHIPPED script, files/kiosk-soak-summary.sh, over a log built in a scratch directory, in the field
# order kiosk-soak.sh writes. Each case states only the fields it varies; the expected lines are derived by hand
# from the script's header and the recipe README's "Reading a long run".
#
# The board runs busybox sh and awk, so each case runs the script as `env -i PATH=<applets> <applets>/sh <script>`
# under the pinned busybox's `sh` and applets (recipes-core/testing/busybox.sh), with no host command on PATH.

bats_require_minimum_version 1.5.0

setup() {
  load ../testing/busybox.sh
  use_busybox
  summary=$BATS_TEST_DIRNAME/files/kiosk-soak-summary.sh
  export KIOSK_SOAK_LOG=$BATS_TEST_TMPDIR/kiosk-soak.log
}

# Append one sample line; each key=value argument overrides a field's default.
sample() {
  local ts=1000 boot=b1 pid=100 rss_total=100000 load1=0.10 temp=45.0 thr=0x0 kv
  for kv; do
    printf -v "${kv%%=*}" %s "${kv#*=}"
  done
  printf 'ts=%s iso=2000-01-01T00:00:00+0000 boot=%s up=1000 load1=%s load5=0.10 load15=0.10 temp=%s thr=%s ' \
    "$ts" "$boot" "$load1" "$temp" "$thr" >>"$KIOSK_SOAK_LOG"
  printf 'memused=100 memavail=900 ent=256 disk=10 browser=wpe pid=%s nproc=100 rss_main=50000 rss_total=%s\n' \
    "$pid" "$rss_total" >>"$KIOSK_SOAK_LOG"
}

# COUNT samples 300 s apart from ts=1000, rss_total rising 1 kB a sample; arguments override every sample.
series() {
  local count=$1 i
  shift
  for ((i = 0; i < count; i++)); do
    sample ts=$((1000 + 300 * i)) rss_total=$((100000 + i)) "$@"
  done
}

# The report line that begins with two spaces and the regular expression LABEL.
report_line() {
  printf '%s\n' "$output" | grep "^  $1" || true
}

@test "a contiguous hour reports every line" {
  local i
  for ((i = 0; i < 13; i++)); do
    if [ "$i" -eq 6 ]; then
      sample ts=$((1000 + 300 * i)) rss_total=$((100000 + i)) temp=52.5 load1=1.37
    else
      sample ts=$((1000 + 300 * i)) rss_total=$((100000 + i))
    fi
  done

  run --separate-stderr env -i PATH="$applets" KIOSK_SOAK_LOG="$KIOSK_SOAK_LOG" "$applets/sh" "$summary"

  [ "$status" -eq 0 ]
  [ -z "$stderr" ]
  expected=$(printf '%s\n' \
    '  samples          13 over 1.0 h' \
    '  reboots          0' \
    '  browser restarts 0' \
    '  samples w/o browser  0 ' \
    '  rss_total range  100000 .. 100012 kB' \
    '  rss_total ends   100000 -> 100012 kB (endpoint delta +12 -- NOT a rate)' \
    '  slope            +12.0 kB/h  (n=13)' \
    '  peak temp        52.5 C' \
    '  peak load1       1.37  (includes the sampler wake-up itself)' \
    '  throttled        0 sample(s) with thr != 0x0')
  [ "$output" = "$expected" ]
}

@test "the last N samples are read" {
  series 5

  run --separate-stderr env -i PATH="$applets" KIOSK_SOAK_LOG="$KIOSK_SOAK_LOG" "$applets/sh" "$summary" 2

  [ "$status" -eq 0 ]
  [ "$(report_line 'samples  *[0-9]')" = "  samples          2 over 0.1 h" ]
  [ "$(report_line 'rss_total ends')" = "  rss_total ends   100003 -> 100004 kB (endpoint delta +1 -- NOT a rate)" ]
}

@test "an N of 0 reads every sample" {
  series 5

  run --separate-stderr env -i PATH="$applets" KIOSK_SOAK_LOG="$KIOSK_SOAK_LOG" "$applets/sh" "$summary" 0

  [ "$status" -eq 0 ]
  [ "$(report_line 'samples  *[0-9]')" = "  samples          5 over 0.3 h" ]
}

@test "an N that is not a number reads every sample" {
  series 5

  run --separate-stderr env -i PATH="$applets" KIOSK_SOAK_LOG="$KIOSK_SOAK_LOG" "$applets/sh" "$summary" x

  [ "$status" -eq 0 ]
  [ "$(report_line 'samples  *[0-9]')" = "  samples          5 over 0.3 h" ]
  [ -z "$stderr" ]
}

@test "a 450 s step is not a gap" {
  series 3
  sample ts=2050

  run --separate-stderr env -i PATH="$applets" KIOSK_SOAK_LOG="$KIOSK_SOAK_LOG" "$applets/sh" "$summary"

  [ "$status" -eq 0 ]
  [ -z "$(report_line 'ts gaps')" ]
}

@test "a 451 s step is a gap and withholds the slope" {
  series 3
  sample ts=2051

  run --separate-stderr env -i PATH="$applets" KIOSK_SOAK_LOG="$KIOSK_SOAK_LOG" "$applets/sh" "$summary"

  [ "$status" -eq 0 ]
  [ "$(report_line 'ts gaps')" = "  ts gaps          1 (largest 451s) <-- series not contiguous" ]
  [ "$(report_line 'slope')" = "  slope            n/a  (ts gap -- memory series is not one contiguous run)" ]
}

@test "a reboot counts once and withholds the slope" {
  series 3
  sample ts=1900 boot=b2
  sample ts=2200 boot=b2

  run --separate-stderr env -i PATH="$applets" KIOSK_SOAK_LOG="$KIOSK_SOAK_LOG" "$applets/sh" "$summary"

  [ "$status" -eq 0 ]
  [ "$(report_line 'reboots')" = "  reboots          1" ]
  [ "$(report_line 'slope')" = "  slope            n/a  (reboot -- memory series is not one contiguous run)" ]
}

@test "a reboot and a gap are both named in the slope line" {
  series 3
  sample ts=2051 boot=b2
  sample ts=2351 boot=b2

  run --separate-stderr env -i PATH="$applets" KIOSK_SOAK_LOG="$KIOSK_SOAK_LOG" "$applets/sh" "$summary"

  [ "$status" -eq 0 ]
  [ "$(report_line 'slope')" = "  slope            n/a  (reboot + ts gap -- memory series is not one contiguous run)" ]
}

@test "a new pid is a browser restart" {
  sample ts=1000 pid=100
  sample ts=1300 pid=100
  sample ts=1600 pid=200

  run --separate-stderr env -i PATH="$applets" KIOSK_SOAK_LOG="$KIOSK_SOAK_LOG" "$applets/sh" "$summary"

  [ "$status" -eq 0 ]
  [ "$(report_line 'browser restarts')" = "  browser restarts 1" ]
}

@test "a browser down and back with the same pid is not a restart" {
  sample ts=1000 pid=100
  sample ts=1300 pid=none
  sample ts=1600 pid=100

  run --separate-stderr env -i PATH="$applets" KIOSK_SOAK_LOG="$KIOSK_SOAK_LOG" "$applets/sh" "$summary"

  [ "$status" -eq 0 ]
  [ "$(report_line 'browser restarts')" = "  browser restarts 0" ]
  [ "$(report_line 'samples w/o browser')" = "  samples w/o browser  1 <-- kiosk was down" ]
}

@test "a browser down and back with a new pid is a restart" {
  sample ts=1000 pid=100
  sample ts=1300 pid=none
  sample ts=1600 pid=200

  run --separate-stderr env -i PATH="$applets" KIOSK_SOAK_LOG="$KIOSK_SOAK_LOG" "$applets/sh" "$summary"

  [ "$status" -eq 0 ]
  [ "$(report_line 'browser restarts')" = "  browser restarts 1" ]
}

@test "two samples give no slope but the endpoint delta" {
  series 2

  run --separate-stderr env -i PATH="$applets" KIOSK_SOAK_LOG="$KIOSK_SOAK_LOG" "$applets/sh" "$summary"

  [ "$status" -eq 0 ]
  [ "$(report_line 'slope')" = \
    "  slope            n/a  (two-point series -- endpoint delta above is the only estimate)" ]
}

@test "exactly half an hour gives no slope" {
  series 7

  run --separate-stderr env -i PATH="$applets" KIOSK_SOAK_LOG="$KIOSK_SOAK_LOG" "$applets/sh" "$summary"

  [ "$status" -eq 0 ]
  [ -z "$(report_line 'slope')" ]
}

@test "past half an hour gives a slope" {
  series 8

  run --separate-stderr env -i PATH="$applets" KIOSK_SOAK_LOG="$KIOSK_SOAK_LOG" "$applets/sh" "$summary"

  [ "$status" -eq 0 ]
  [ "$(report_line 'slope')" = "  slope            +12.0 kB/h  (n=8)" ]
}

@test "a throttled sample is counted" {
  sample ts=1000
  sample ts=1300 thr=0x50005
  sample ts=1600

  run --separate-stderr env -i PATH="$applets" KIOSK_SOAK_LOG="$KIOSK_SOAK_LOG" "$applets/sh" "$summary"

  [ "$status" -eq 0 ]
  [ "$(report_line 'throttled')" = "  throttled        1 sample(s) with thr != 0x0" ]
}

@test "a missing log fails and names the log" {
  run --separate-stderr env -i PATH="$applets" KIOSK_SOAK_LOG="$KIOSK_SOAK_LOG" "$applets/sh" "$summary"

  [ "$status" -ne 0 ]
  [ -z "$output" ]
  [[ "$stderr" == *"$KIOSK_SOAK_LOG"* ]]
}
