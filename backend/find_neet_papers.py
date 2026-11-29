import httpx
import asyncio
from bs4 import BeautifulSoup

headers = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
}

async def find_english_neet():
    async with httpx.AsyncClient(headers=headers, verify=False, timeout=15.0) as client:
        r = await client.get('https://neet.nta.nic.in/archive/', follow_redirects=True)
        soup = BeautifulSoup(r.text, 'html.parser')
        papers = []
        for a in soup.find_all('a', href=True):
            txt = a.get_text().strip()
            href = a['href']
            if 'neet qp' in txt.lower() or 'neet question paper' in txt.lower():
                papers.append((txt, href))
        print("Total NEET Question Papers found on archive:", len(papers))
        for t, h in papers[:10]:
            print(f"  {t} -> {h}")

if __name__ == '__main__':
    asyncio.run(find_english_neet())
