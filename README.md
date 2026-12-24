# Google Associate Cloud Engineer question exporter

This Python command-line app uses these confirmed mappings as anchors: `303702 -> 290`, `303708 -> 300`, `414922 -> 340`, `414928 -> 346`, `414929 -> 347`, and `419697 -> 370`. From each anchor, it changes the post ID and question number together by one. It walks upward until a blank/missing page, then walks downward until another blank/missing page, and then proceeds to the next anchor. It does not use the ExamTopics listing, which may redirect to login, or follow the “Show Suggested Answer” link. It writes an interactive HTML quiz where you can choose an answer and check it against a selected answer visible on the discussion page. ExamTopics marks answers as community supported, so verify them independently. The app does not log in or bypass access controls. Site layout and access rules can change; use it only in line with ExamTopics' terms and applicable law.

## Run it

1. Install Python 3.10 or newer.
2. Open PowerShell in this folder.
3. Create and activate a virtual environment, then install dependencies:

   ```powershell
   py -m venv .venv
   .\.venv\Scripts\Activate.ps1
   py -m pip install -r requirements.txt
   ```

4. Search 50 question numbers and save found entries as an interactive quiz:

   ```powershell
   py .\examtopics_ace.py
   ```

   Open `ace_questions.html` in a browser. `--count 50` limits the total number of exact ID/question pairs checked, including the six confirmed anchors. For every anchor, the script walks up first, then down; after both directions end it moves to the next anchor. The HTML file is updated after every question found, so Ctrl+C leaves the partial quiz available. Choose another search cap and output path with:

   ```powershell
   py .\examtopics_ace.py --count 20 --output .\recent_questions.html
   ```

`--id-radius` controls the maximum number of paired steps to walk in each direction from an anchor. Increase it if you want longer walks, for example `--id-radius 100`. Requests are spaced by 3 seconds by default. On HTTP 429, the program honors `Retry-After`, retries up to three times, then stops and leaves the partial HTML file in place. If the site changes its HTML structure or does not show an answer on a discussion page, the program reports the issue; the HTML quiz will mark that question as having no available answer key.
