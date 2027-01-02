# Math for the drill-down pages

`math_assets_html()` (emc2p/entity_graph/tree_page.py) inlines these into a
page whose data holds math, so `DataViewer.richText` can typeset `$...$` and
`$$...$$` offline, with nothing fetched:

- `temml.min.js`: [Temml](https://temml.org) 0.14.1 (TeX to MathML), from
  npm `temml`'s `dist/`. MIT, see `LICENSE-temml.txt`.
- `temml-stix2.css`: Temml's `dist/Temml-STIX2.css`, its font `src` replaced
  by a placeholder the build fills with the font below as a data URI.
- `STIXTwoMath-subset.woff2`: STIX Two Math (npm `@fontsource/stix-two-math`
  6.0.0), cut to Latin, Greek, math operators, arrows, delimiters and the
  bold/italic/script/double-struck alphabets (MATH table kept). OFL, see
  `OFL-STIX-Two.txt`. Made with:

  ```bash
  uvx --with brotli --from fonttools pyftsubset stix-two-math-math-400-normal.woff2 \
    --unicodes="U+0020-007E,U+00A0-00FF,U+0131,U+0237,U+02C6-02DC,U+0300-036F,U+0391-03C9,U+03D0-03F6,U+2000-206F,U+2100-214F,U+2190-21FF,U+2200-22FF,U+2308-230B,U+2329-232A,U+23B4-23B5,U+23DC-23E1,U+25A1,U+25B3,U+25B7,U+25BD,U+25C1,U+25CB,U+27C0-27FF,U+2980-29FF,U+2A00-2A2F,U+2A7D-2AB8,U+1D400-1D467,U+1D49C-1D4CF,U+1D538-1D56B,U+1D6A8-1D71B,U+1D7CE-1D7FF" \
    --layout-features='*' --flavor=woff2 --output-file=STIXTwoMath-subset.woff2
  ```
