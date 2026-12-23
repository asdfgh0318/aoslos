# Vendored and pinned third-party browser code

| Library | Version | Licence | Here? | Integrity (sha384) |
|---|---|---|---|---|
| satellite.js (`dist/satellite.min.js`) | 5.0.0 | MIT (`satellite.js-5.0.0/LICENSE.md`) | copied, 23 KB | `sha384-e6V1JVpc+kVNTxT0gEOla7yL4c92Romsw7itPoipfzHbEjzUwPhTv6oeVDMHHzqT` |
| CesiumJS `Cesium.js` | 1.124.0 | Apache-2.0 | no: `Build/Cesium` is 19 MB | `sha384-5oazsHA45lZs9jgvxUv40qbMATfjwmtR/wQePfqDAeIDIhGmSK2V0gpRoCpZVBzJ` |
| CesiumJS `Widgets/widgets.css` | 1.124.0 | Apache-2.0 | no | `sha384-ghEeMdcWWzRv/BPeUcX835vcKDGrxvROXisl/Btpv3GeekBUXTSPVcFJpI1Tcrgp` |

Source: the npm registry tarballs, fetched 2026-12-23. The same three hashes were computed from the
jsDelivr files the page loads and matched. Check the copy:

    echo "sha384-$(openssl dgst -sha384 -binary web/vendor/satellite.js-5.0.0/satellite.min.js | openssl base64 -A)"

Nothing loads these files yet: the change to `web/index.html` is proposed in `docs/infra.md`.
