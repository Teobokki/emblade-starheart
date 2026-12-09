# Emblade Starheart 1.5.1

Fixes PowerPoint struggling to save the deck while owner mode is running.

* The owner worker no longer opens your PowerPoint file in a way that blocks PowerPoint's save (it used a read handle without share-delete, so PowerPoint's rename/replace on save could hit a sharing violation). Reads now use share-read/write/delete and only ever touch a private copy once the file has been quiet for 12 seconds.
* It no longer reads other decks that were changed in the last minute, no longer rescans Downloads/OneDrive every 4 seconds (every 20 s), and runs at below-normal priority (also LibreOffice), so PowerPoint stays responsive.
