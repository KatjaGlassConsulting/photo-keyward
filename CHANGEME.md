# photo-keyward release notes

## 0.2.1 — 2026-12-21

- In Cut Mode, press `Del` to move the displayed photo and its companions to trash. Use `Ctrl+Z` to restore it.

## 0.2.0 — 2026-12-21

### RAW companions

- Trash, undo and **Export Dates from RAW** support [19 RAW extensions](README.md#supported-formats). The command remains `keyward-export-dates`.

### Cut Mode

- Open **View → Cut Mode** (`Ctrl+M`) to browse JPEGs in the current Keys filter.
- Drag a frame to crop at the original aspect ratio. Move it or resize it using the corner handles. A thirds grid and shaded margins help with framing.
- Press `Enter` to save. **View → Next Image After Cut** controls automatic navigation. At the last image, Cut Mode stays open.
- Hold Space to compare with the original. Press `O` to start a new crop from it.

### Backups and recovery

- Saving replaces the JPEG in place after copying its previous contents to a numbered backup in `trash`. RAW and XMP sidecars stay untouched.
- Crops use full-resolution pixels and JPEG quality 98 with 4:4:4 sampling. Re-encoding is lossy.
- Hold Space and press `Enter`, or press `O` then `Enter` without drawing a frame, to restore the first backup (`_cut_001`) including its original metadata.
- Press `Ctrl+Z` in Cut Mode to undo the last crop or restoration and return to that photo.

### Performance and reliability

- Previews load in the background with a three-image cache and preloading of nearby JPEGs.
- Saves run in the background. The app verifies the backup and output before replacing the photo and waits for pending writes before closing.

See the [Cut Mode guide](README.md#cut-mode) for the full workflow.
