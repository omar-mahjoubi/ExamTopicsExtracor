# Google Associate Cloud Engineer question exporter

This Python command-line app starts from the confirmed individual discussion URL `post ID 414929 -> question 347`, probes nearby post IDs while searching forward for newer questions, then fills the requested count with older questions if needed. It does not use the ExamTopics listing, which may redirect to login, or follow the “Show Suggested Answer” link. It writes an interactive HTML quiz where you can choose an answer and check it against a selected answer visible on the discussion page. ExamTopics marks answers as community supported, so verify them independently. The app does not log in or bypass access controls. Site layout and access rules can change; use it only in line with ExamTopics' terms and applicable law.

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

   Open `ace_questions.html` in a browser. `--count 50` means 50 question numbers are attempted after the confirmed Question #347 anchor, whether or not every discussion URL exists. The HTML file is written immediately and updated after every question found, so Ctrl+C leaves the partial quiz available. Choose another search count and output path with:

   ```powershell
   py .\examtopics_ace.py --count 20 --output .\recent_questions.html
   ```

`--id-radius` controls how many nearby discussion IDs are checked on either side of the predicted ID. Increase it if the site has larger ID gaps, for example `--id-radius 8`. Requests are spaced by 3 seconds by default. On HTTP 429, the program honors `Retry-After`, retries up to three times, then stops and leaves the partial HTML file in place. If the site changes its HTML structure or does not show an answer on a discussion page, the program reports the issue; the HTML quiz will mark that question as having no available answer key.
