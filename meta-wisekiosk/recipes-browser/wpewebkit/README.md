# wpewebkit

`wpewebkit_%.bbappend` names the engine to the vulnerability scan. It sets `CVE_PRODUCT` to
`wpewebkit:wpe_webkit webkitgtk:webkitgtk`, the two products NVD files the engine's CVEs under. The
recipe from `meta-webkit` sets none, so the scan would look for `wpewebkit`, which NVD files nothing
under.

## How it fits

- WPE WebKit and WebKitGTK share the engine and its version numbers, so the recipe's version is
  matched under both names.
- What a change like this costs to rebuild is owned by
  [`docs/image.md`](../../../docs/image.md) §"What a rebuild costs".
- How the scan is read, and the engine's CVEs it cannot match:
  [`docs/security.md`](../../../docs/security.md) §"Reading the CVE report".
- The bbappend is deleted once the pinned `meta-webkit` sets the same `CVE_PRODUCT`.

Part of [vulnerabilities in the image](../../../docs/security.md).

## Knobs

- The product names: `CVE_PRODUCT` in `wpewebkit_%.bbappend`.
