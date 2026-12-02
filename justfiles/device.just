# Reads: kiosk-host, py

[group('device')]
[doc("Show whether the kiosk service is active, the booted slot and the boot-order counters")]
kiosk-status host=kiosk-host:
    tools/kiosk-ssh.sh {{host}} 'systemctl is-active kiosk; rauc status; fw_printenv BOOT_ORDER BOOT_A_LEFT BOOT_B_LEFT'

[group('device')]
[doc("Sweep a /24 and report Raspberry Pi OUIs from the best neighbour table available")]
find cidr:
    tools/kiosk-find.sh {{cidr}}

[group('device')]
[doc("Read the panel's buffer into a PNG, and fail if it is blank")]
screenshot host=kiosk-host out="":
    {{py}} meta-wisekiosk/recipes-core/kiosk-drmgrab/kiosk-screenshot.py {{host}} {{out}}
