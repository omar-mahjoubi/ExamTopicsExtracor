"""Save the newest publicly visible ExamTopics ACE questions and answers.

Use only where permitted by ExamTopics' terms and applicable law. This script
does not sign in, bypass access controls, or attempt to defeat rate limits.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import html
import os
import re
import sys
import time
from pathlib import Path

import requests
from bs4 import BeautifulSoup


BASE_URL = "https://www.examtopics.com/exams/google/associate-cloud-engineer/view/"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; ACEStudyNotes/1.0)"}
DISCUSSION_TEMPLATE = (
    "https://www.examtopics.com/discussions/google/view/"
    "{post_id}-exam-associate-cloud-engineer-topic-1-question-{question}-discussion/"
)
KNOWN_PAIRS = {
    290: 303702,
    300: 303708,
    340: 414922,
    346: 414928,
    347: 414929,
    370: 419697,
}


class RateLimitError(RuntimeError):
    """ExamTopics kept returning HTTP 429 after respectful retries."""


def get_with_backoff(
    session: requests.Session, url: str, delay: float, retries: int = 3,
) -> requests.Response:
    """Throttle requests and honor Retry-After without rotating identity."""
    for attempt in range(retries + 1):
        if delay:
            time.sleep(delay)
        response = session.get(url, timeout=25, headers=HEADERS)
        if response.status_code != 429:
            return response
        if attempt >= retries:
            raise RateLimitError(
                f"ExamTopics returned HTTP 429 after {retries} retries. "
                "The script stopped to respect the site's rate limit. Try again later."
            )
        retry_after = response.headers.get("Retry-After", "")
        wait_seconds = 0.0
        if retry_after:
            try:
                wait_seconds = max(0.0, float(retry_after))
            except ValueError:
                try:
                    wait_until = parsedate_to_datetime(retry_after)
                    if wait_until.tzinfo is None:
                        wait_until = wait_until.replace(tzinfo=timezone.utc)
                    wait_seconds = max(0.0, (wait_until - datetime.now(timezone.utc)).total_seconds())
                except (TypeError, ValueError, OverflowError):
                    wait_seconds = 0.0
        if wait_seconds <= 0:
            wait_seconds = max(5.0, delay * (2 ** (attempt + 1)))
        print(f"HTTP 429 rate limit. Waiting {wait_seconds:.0f} seconds before one retry.", file=sys.stderr)
        time.sleep(wait_seconds)
    raise AssertionError("unreachable")


def clean(node) -> str:
    return "\n".join(line.strip() for line in node.get_text("\n").splitlines() if line.strip())


def parse_discussion_page(soup: BeautifulSoup, question_number: int, url: str) -> dict[str, object] | None:
    """Extract one ACE item from its individual ExamTopics discussion page."""
    whole_text = clean(soup)
    page_q = re.search(r"Question\s*(?:#|number)?\s*:?\s*(\d+)", whole_text, re.I)
    if page_q and int(page_q.group(1)) != question_number:
        return None

    choices = []
    for node in soup.select(".multi-choice-item, .choice-list li, .question-choices li"):
        letter_node = node.select_one("[data-choice-letter], .multi-choice-letter")
        letter = (letter_node.get("data-choice-letter") or letter_node.get_text(" ", strip=True)).strip(" .") if letter_node else ""
        letter_match = re.search(r"\b([A-F])\b", letter.upper())
        if letter_match:
            letter = letter_match.group(1)
            if letter_node:
                letter_node.extract()
            for badge in node.select(".most-voted-answer-badge"):
                badge.decompose()
            choices.append({"letter": letter, "text": clean(node)})

    if len(choices) < 2:
        # Some discussion pages render the choices as plain text rather than
        # list items. Read the initial consecutive A/B/C... lines and retain
        # wrapped continuation lines until the next choice or discussion UI.
        lines = [re.sub(r"\s+", " ", line).strip() for line in soup.get_text("\n").splitlines()]
        plain_choices = []
        current_letter = ""
        current_text: list[str] = []
        started = False
        stop = re.compile(r"^(show suggested answer|selected answer|correct answer|comments|most recent|highly voted|upvoted|exam associate cloud engineer topic)", re.I)
        for line in lines:
            if not line:
                continue
            option = re.match(r"^([A-F])\s*[.)]\s*(.*)$", line)
            if option:
                letter, text = option.group(1), option.group(2)
                if letter == "A":
                    started = True
                if started:
                    if current_letter:
                        plain_choices.append({"letter": current_letter, "text": " ".join(current_text).strip()})
                    current_letter, current_text = letter, [text] if text else []
                continue
            if started:
                if stop.search(line):
                    break
                if current_letter:
                    current_text.append(line)
        if current_letter:
            plain_choices.append({"letter": current_letter, "text": " ".join(current_text).strip()})
        if len(plain_choices) >= 2:
            choices = plain_choices

    if len(choices) < 2:
        return None

    answer = ""
    direct = soup.select_one(".question-answer .ml-1, .correct-answer, [data-correct-answer]")
    if direct:
        answer = direct.get("data-correct-answer", "") or direct.get_text(" ", strip=True)
        match = re.search(r"\b([A-F])\b", answer.upper())
        answer = match.group(1) if match else ""
    if not answer:
        match = re.search(r"(?:Selected\s+Answer|Correct\s+Answer|Suggested\s+Answer)\s*:?\s*([A-F])\b", whole_text, re.I)
        answer = match.group(1).upper() if match else ""

    prompt_node = soup.select_one(".question-body .card-text, .question-text, .question-body")
    prompt = clean(prompt_node) if prompt_node else ""
    if not prompt:
        # Fallback to text before the first answer choice.
        marker = re.search(r"(?:^|\n)\s*A\s*[.)]\s*", whole_text)
        prompt = whole_text[:marker.start()].strip() if marker else whole_text
    prompt = re.sub(r"^.*?Question\s*(?:#|number)?\s*:?\s*\d+[^\n]*\n", "", prompt, count=1, flags=re.I | re.S).strip()
    return {"number": str(question_number), "text": prompt, "choices": choices, "answer": answer, "url": url}


def fetch_pair(
    session: requests.Session, question_number: int, post_id: int, delay: float,
) -> dict[str, object] | None:
    """Fetch one exact ID/question pair; None means blank, missing, or mismatch."""
    if post_id < 1 or question_number < 1:
        return None
    url = DISCUSSION_TEMPLATE.format(post_id=post_id, question=question_number)
    response = get_with_backoff(session, url, delay)
    if response.status_code == 404:
        return None
    response.raise_for_status()
    return parse_discussion_page(BeautifulSoup(response.text, "html.parser"), question_number, url)


def write_html(path: Path, questions: list[dict[str, object]]) -> None:
    cards = []
    for q in questions:
        choices_html = "".join(
            f'<label class="choice"><input type="radio" name="q{q["number"]}" value="{html.escape(c["letter"], quote=True)}"> '
            f'<strong>{html.escape(c["letter"])}</strong>. {html.escape(c["text"])}</label>'
            for c in q["choices"]
        )
        cards.append(
            f'<article class="question" data-answer="{html.escape(q["answer"], quote=True)}">'
            f'<h2>Question #{html.escape(q["number"])}</h2><p>{html.escape(q["text"])}</p>'
            f'<fieldset><legend>Choose one answer</legend>{choices_html}</fieldset>'
            f'<button type="button" class="check">Check answer</button> '
            f'<span class="result" aria-live="polite"></span>'
            f'<details><summary>Show answer</summary><p>ExamTopics displayed answer: <strong>{html.escape(q["answer"] or "not found on the discussion page")}</strong>. This is a community-suggested answer.</p></details>'
            f'</article>'
        )
    document = '''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Google Associate Cloud Engineer practice questions</title>
<style>
body{font:16px/1.55 system-ui,sans-serif;max-width:900px;margin:2rem auto;padding:0 1rem;color:#18212b;background:#f5f7fa}h1{line-height:1.2}.note{background:#fff4d6;padding:1rem;border-radius:.5rem}.question{background:white;padding:1.25rem;margin:1rem 0;border-radius:.6rem;box-shadow:0 1px 5px #0002}.choice{display:block;padding:.55rem;margin:.35rem 0;border:1px solid #ccd4df;border-radius:.4rem;cursor:pointer}.choice:has(input:checked){border-color:#1769aa;background:#eef7ff}button{padding:.55rem .9rem;cursor:pointer}.result{font-weight:700;margin-left:.5rem}.correct{color:#137333}.wrong{color:#b3261e}details{margin-top:.8rem}fieldset{border:0;padding:0;margin:1rem 0}legend{font-weight:700}
</style></head><body><h1>Google Associate Cloud Engineer practice questions</h1>
<p class="note">Questions and answer keys are from ExamTopics. The site labels these answers as community supported; verify explanations against current Google Cloud documentation.</p>
''' + "\n".join(cards) + '''
<script>document.querySelectorAll('.question').forEach(card=>{card.querySelector('.check').addEventListener('click',()=>{const picked=card.querySelector('input:checked');const result=card.querySelector('.result');if(!picked){result.textContent='Select an answer first.';result.className='result';return;}if(!card.dataset.answer){result.textContent='No answer key was found on the discussion page.';result.className='result';return;}const ok=picked.value===card.dataset.answer;result.textContent=ok?'Correct.':'Not quite. The displayed answer is '+card.dataset.answer+'.';result.className='result '+(ok?'correct':'wrong');});});</script>
</body></html>'''
    temporary_path = path.with_name(path.name + ".tmp")
    temporary_path.write_text(document, encoding="utf-8")
    os.replace(temporary_path, path)


def main() -> int:
    parser = argparse.ArgumentParser(description="Save recent public ACE discussion questions to an interactive HTML quiz.")
    parser.add_argument("--count", type=int, default=50, help="number of newest question numbers to search (default: 50)")
    parser.add_argument("--output", type=Path, default=Path("ace_questions.html"), help="output interactive HTML file")
    parser.add_argument("--delay", type=float, default=3.0, help="seconds between candidate URL requests (default: 3)")
    parser.add_argument("--id-radius", type=int, default=50, help="maximum paired steps to walk in each direction from each anchor (default: 50)")
    args = parser.parse_args()
    if args.count < 1 or args.delay < 0 or args.id_radius < 0:
        parser.error("--count must be positive; --delay and --id-radius cannot be negative")

    session = requests.Session()
    newest_by_number: dict[int, dict[str, object]] = {}

    def save_progress() -> None:
        ordered = [newest_by_number[n] for n in sorted(newest_by_number, reverse=True)]
        write_html(args.output, ordered)

    # Save every confirmed pair first, then walk both directions from each
    # anchor. A blank ends that direction; after up and down both end, advance
    # to the next anchor.
    searched = 0
    rate_limited = False
    checked: dict[tuple[int, int], dict[str, object] | None] = {}

    def check_and_save(question_number: int, post_id: int) -> dict[str, object] | None:
        nonlocal searched
        pair = (question_number, post_id)
        if pair in checked:
            return checked[pair]
        if searched >= args.count:
            return None
        item = fetch_pair(session, question_number, post_id, args.delay)
        checked[pair] = item
        searched += 1
        if item:
            newest_by_number[question_number] = item
            save_progress()
            print(f"Found Question #{question_number} (discussion ID {post_id}); saved {len(newest_by_number)} entries.")
        return item

    try:
        # Validate and preserve every supplied pair before exploring around it.
        for question_number, post_id in sorted(KNOWN_PAIRS.items(), reverse=True):
            if searched >= args.count:
                break
            check_and_save(question_number, post_id)

        for question_number, post_id in sorted(KNOWN_PAIRS.items(), reverse=True):
            if searched >= args.count:
                break
            for direction in (1, -1):
                for step in range(1, args.id_radius + 1):
                    if searched >= args.count:
                        break
                    candidate_question = question_number + direction * step
                    candidate_post = post_id + direction * step
                    item = check_and_save(candidate_question, candidate_post)
                    if item is None:
                        edge = "upper" if direction > 0 else "lower"
                        print(
                            f"Blank at post ID {candidate_post}, Question #{candidate_question}; "
                            f"{edge} direction ended for anchor ({post_id}, {question_number}).",
                            file=sys.stderr,
                        )
                        break
    except RateLimitError as exc:
        print(str(exc), file=sys.stderr)
        rate_limited = True
    except KeyboardInterrupt:
        save_progress()
        print(f"\nStopped by user after searching {searched} question numbers. Saved {len(newest_by_number)} entries to {args.output.resolve()}.")
        return 130

    newest = [newest_by_number[n] for n in sorted(newest_by_number, reverse=True)]
    if not newest:
        print("No discussion questions were found; no HTML file was written.", file=sys.stderr)
        return 2
    numbers = [int(q["number"]) for q in newest]
    print(f"Searched {searched} question numbers; saved {len(newest)} found entries (# {min(numbers)} through # {max(numbers)}) to {args.output.resolve()}")
    if rate_limited:
        print("The partial HTML file is saved. Run again later to retry the requested search range.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
