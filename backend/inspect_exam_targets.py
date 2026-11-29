import httpx
import asyncio
from bs4 import BeautifulSoup
import re

headers = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
}

async def inspect():
    async with httpx.AsyncClient(headers=headers, verify=False, timeout=15.0) as client:
        # 1. Check NTA main site for NEET previous papers / downloads
        for u in [
            'https://nta.ac.in/Downloads',
            'https://neet.nta.nic.in/archive/',
            'https://neet.nta.nic.in/document-category/neetug-2025-public-notices/',
            'https://neet.nta.nic.in/document-category/neetug-2024-public-notices/',
            'https://www.upsc.gov.in/examinations/previous-question-papers/',
            'https://www.upsc.gov.in/examinations/civil-services-preliminary-examination-2024/',
            'https://www.upsc.gov.in/examinations/civil-services-examination-2023/',
            'https://www.cbse.gov.in/cbsenew/question-paper.html',
        ]:
            try:
                r = await client.get(u, follow_redirects=True)
                print(f'{r.status_code} | {u} -> final: {r.url}')
                soup = BeautifulSoup(r.text, 'html.parser')
                links = []
                for a in soup.find_all('a', href=True):
                    href = a['href']
                    txt = a.get_text().strip()
                    if any(w in href.lower() or w in txt.lower() for w in ['neet', 'question', 'paper', 'civil', 'csp', 'sqp', '.pdf']):
                        links.append(f"{txt[:40]} -> {href}")
                print(f"  Found {len(links)} candidate links. Sample: {links[:3]}")
            except Exception as e:
                print(f'ERR | {u} -> {e.__class__.__name__}: {e}')

if __name__ == '__main__':
    asyncio.run(inspect())
