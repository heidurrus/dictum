# Dictum icon: grille

Paths mirror the repo. Copy them over the old files.

- packaging/macos/AppIcon.icns: app icon for macOS (light squircle body, grille inside). 16 to 64 px use the simplified 5x5 grille.
- packaging/macos/dictumTemplate.png, dictumTemplate@2x.png: menu bar template glyph, 18 and 36 px. macOS tints it; the app already draws the red dot while recording.
- packaging/windows/Dictum.ico: round icon, 16 to 256 px. 16 to 48 px use the simplified grille.
- docs/design/icon/: sources. dictum.svg (round, full), dictum-small.svg (round, for 48 px and below), dictum-mac.svg / dictum-mac-small.svg, dictum-menubar.svg, dictum-1024.png, dictum-mac-1024.png.
- docs/design/icon/icon-composer/: three layers for Icon Composer on macOS 26 (background, holes, wave).
- site/index.html: the site with the new favicon built in. site/favicon.svg and site/apple-touch-icon.png are the same icons as separate files.

Old files that the new icon replaces and nothing else uses: docs/design/icon/dictum.icns, dictum.iconset/, candidates.*, dictum-variants.png, dictum.html.
