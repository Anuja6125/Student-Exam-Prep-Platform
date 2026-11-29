import httpx
import asyncio
from bs4 import BeautifulSoup
from urllib.parse import urljoin
import re

headers = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
}

async def check():
    async with httpx.AsyncClient(headers=headers, verify=False, timeout=15.0) as client:
        # Check neet.nta.nic.in/archive/
        print("=== CHECKING NEET ARCHIVE ===")
        r = await client.get('https://neet.nta.nic.in/archive/', follow_redirects=True)
        soup = BeautifulSoup(r.text, 'html.parser')
        for a in soup.find_all('a', href=True):
            href = a['href']
            txt = a.get_text().strip()
            if any(w in href.lower() or w in txt.lower() for w in ['question', 'paper', 'key', 'omr', 'ans', '.pdf']):
                full = urljoin('https://neet.nta.nic.in/archive/', href)
                print(f"NEET ARCHIVE: {txt[:40]} -> {full}")

        # Check cbse.gov.in/cbsenew/question-paper.html
        print("=== CHECKING CBSE PREVIOUS PAPERS ===")
        r = await client.get('https://www.cbse.gov.in/cbsenew/question-paper.html', follow_redirects=True)
        soup = BeautifulSoup(r.text, 'html.parser')
        # Check headings or tables
        headings = [h.get_text().strip() for h in soup.find_all(['h1', 'h2', 'h3', 'h4', 'th']) if 'question' in h.get_text().lower() or '202' in h.get_text()]
        print("CBSE headings:", headings[:5])
        sample_links = []
        for a in soup.find_all('a', href=True):
            href = a['href']
            txt = a.get_text().strip()
            if '202' in href:
                sample_links.append((txt, href))
        print(f"CBSE total year-based paper links: {len(sample_links)}")
        for t, h in sample_links[:5]:
            print(f"  CBSE: {t} -> {h}")

if __name__ == '__main__':
    asyncio.run(check())
