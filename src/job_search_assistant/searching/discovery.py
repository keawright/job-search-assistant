"""Independent title, board, employer and specialization discovery strategies."""
import json
import re
from pathlib import Path
from urllib.parse import quote, urljoin, parse_qs, urlsplit
from bs4 import BeautifulSoup
from .normalization import Posting

PRIMARY = ['Engineering Manager','Senior Engineering Manager','Software Engineering Manager',
           'Software Development Manager','Platform Engineering Manager','Infrastructure Engineering Manager',
           'Backend Engineering Manager','Data Engineering Manager','Technical Program Manager',
           'Senior Technical Program Manager','Engineering Program Manager','Technical Delivery Manager']
SECONDARY = ['Technical Project Manager','IT Program Manager','Director of Engineering',
             'Director of Software Engineering','Director of Technical Program Management','Director of Technology',
             'Engineering Delivery Manager','Development Manager','Agile Delivery Manager',
             'Organizational Change Manager','Organizational Change Management Lead','Technical Operations Manager',
             'Associate Director of Engineering','Associate Director, Technology','Senior Project Manager',
             'Program Manager','Delivery Manager','Change Management Manager']
BOARDS = ['linkedin.com/jobs','ca.indeed.com','wellfound.com','welcometothejungle.com','builtin.com',
          'remote.co','weworkremotely.com','remoteok.com','workintech.ca','careerbeacon.com','digitalnovascotia.com',
          'jobs.novascotia.ca','jobs.smartrecruiters.com','myworkdayjobs.com','bamboohr.com','jobvite.com','icims.com',
          'job-boards.greenhouse.io','jobs.ashbyhq.com','jobs.lever.co']
# Discovery seeds, not claims that an employer currently has a suitable vacancy.
EMPLOYERS = {
    'saas': 'Clio Jobber JaneApp Thinkific D2L AbsorbSoftware FreshBooks Hootsuite Unbounce Vidyard 1Password Ada Loopio Docebo Float TouchBistro Lightspeed Coveo Rewind Plooto',
    'infrastructure': 'GrafanaLabs Elastic MongoDB Confluent Redis CockroachLabs ClickHouse Temporal HashiCorp Cloudflare Fastly Tailscale Docker GitLab GitHub Canonical Sentry Honeycomb Datadog Render',
    'fintech': 'Wealthsimple KOHO NeoFinancial Borrowell Wave Stripe Affirm Mercury Brex Ramp FloatFinancial Shakepay Coinbase Kraken AnchorageDigital Chainalysis TRMLabs DapperLabs Alchemy',
    'atlantic': 'DashSocial Introhive Verafin CoLab Spellbook SonraiSecurity BeyondTrust REDspace DashQ Proposify SimplyCast Mariner Eastlink BellAtlantic Rogers CGI NTTData IBM Deloitte Accenture MOBIA Bulletproof IMP Lixar Kainos Wattpad Salesforce GeneralDynamics LockheedMartin Ultra',
    'health-commerce': 'Fullscript League Maple Felix Dialogue PointClickCare Jane WELL Shopify Faire Instacart ApplyDigital TELUSHealth LifeRaft SpryPoint CarbonCure OpusFundServices Citco',
}


def plan():
    queries = [('title', f'"{title}" (Canada remote OR Halifax) jobs -filetype:pdf') for title in PRIMARY + SECONDARY]
    queries += [('Halifax area', f'"{title}" (Halifax OR Dartmouth OR Bedford OR "Nova Scotia") careers -filetype:pdf')
                for title in [*PRIMARY, 'IT Project Manager', 'Director of Technology', 'Change Manager', 'Delivery Manager']]
    queries += [('related title', f'\"{title}\" Canada remote careers') for title in ['DevOps Manager','Site Reliability Engineering Manager','Developer Experience Manager','Head of Engineering','Cloud Engineering Manager','Manager, Infrastructure','Engineering Enablement Lead']]
    queries += [('board', f'site:{board} ("engineering manager" OR "technical program manager" OR "delivery manager") (Canada OR Halifax)') for board in BOARDS]
    queries += [('specialization', f'("engineering manager" OR "program manager") {term} Canada remote careers')
                for term in ['platform','infrastructure','backend','distributed systems','data platform','SaaS','IAM identity','fintech','organizational transformation']]
    for category, names in EMPLOYERS.items():
        queries += [('employer:' + category, f'"{name}" careers ("engineering manager" OR "program manager" OR "delivery manager") Canada') for name in names.split()]
    return queries


def web_search(query, client):
    page = client.get('https://html.duckduckgo.com/html/?q=' + quote(query))
    soup = BeautifulSoup(page.html,'html.parser')
    if not soup.select('a.result__a') and re.search('captcha|anomaly|challenge',page.html,re.I):
        raise ValueError('Search blocked by anti-bot challenge; no bypass attempted')
    if not soup.select('a.result__a') and not re.search(r'no results|no-results',page.html,re.I):
        raise ValueError('Search response format unrecognized; results not established')
    for a in soup.select('a.result__a')[:15]:
        href = urljoin(page.url,a.get('href',''))
        href = parse_qs(urlsplit(href).query).get('uddg',[href])[0]
        if href.startswith('https://'):
            yield Posting(href,title=a.get_text(' ',strip=True),source='Search: ' + query)


def ats_board(platform, board, client):
    if platform == 'greenhouse':
        data = client.get(f'https://boards-api.greenhouse.io/v1/boards/{quote(board)}/jobs?content=true', True)
        for j in data['jobs']:
            yield Posting(j['absolute_url'],board,j['title'],BeautifulSoup(j.get('content',''),'html.parser').get_text(' ',strip=True),
                          j.get('location',{}).get('name',''),source=f'Greenhouse board:{board}',full_text=bool(j.get('content')),
                          application_evidence='Listed in public employer ATS feed')
    elif platform == 'lever':
        data = client.get(f'https://api.lever.co/v0/postings/{quote(board)}?mode=json', True)
        for j in data:
            text = j.get('descriptionPlain','') + ' ' + ' '.join(x.get('text','') + ' ' + BeautifulSoup(x.get('content',''),'html.parser').get_text(' ',strip=True) for x in j.get('lists',[]))
            yield Posting(j['hostedUrl'],board,j['text'],text,j.get('categories',{}).get('location',''),
                          j.get('workplaceType','unknown'),posted='',source=f'Lever board:{board}',full_text=len(text.strip())>=100,
                          application_evidence='Listed in public employer ATS feed')
    elif platform == 'ashby':
        data = client.get(f'https://api.ashbyhq.com/posting-api/job-board/{quote(board)}', True)
        for j in data['jobs']:
            if j.get('isListed') is False: continue
            locations = [j.get('location')] + [entry.get('location') for entry in (j.get('secondaryLocations') or [])]
            location = '; '.join(dict.fromkeys(label for label in locations if label))
            yield Posting(j['jobUrl'],board,j['title'],j.get('descriptionPlain',''),location,
                          'remote' if j.get('isRemote') else 'unknown',source=f'Ashby board:{board}',full_text=bool(j.get('descriptionPlain')),
                          application_evidence='Listed in public employer ATS feed')


def capture_postings(folder):
    """Import connected-search evidence when local sockets are unavailable.

    Search excerpts remain unverified; a separate full-text retrieval or grounded
    review is required before promotion. Each raw response retains its query log.
    """
    if not folder: return
    for path in sorted(Path(folder).glob('*.txt')):
        raw = path.read_text(encoding='utf-8')
        pattern = r'^([^\n]+) \((https?://[^\s]+)\)\n'
        matches = list(re.finditer(pattern,raw,re.M))
        for i,m in enumerate(matches):
            text = raw[m.end():matches[i+1].start() if i+1<len(matches) else len(raw)]
            title,company=m[1],''
            if ' @ ' in title:
                title,company=title.split(' @ ',1); company=company.split(' | ')[0]
            elif ' at ' in title:
                title,company=title.rsplit(' at ',1); company=company.split(' | ')[0].split(' ? ')[0]
            title=re.sub(r'^Job Application for ', '', title)
            board=board_from_url(m[2])
            if not company and board: company=board[1]
            yield Posting(m[2],company=company,title=title,description=text,source=f'Connected search capture:{path.name}')


def board_from_url(url):
    p=urlsplit(url); bits=p.path.strip('/').split('/')
    if not bits or not bits[0]: return None
    if p.hostname in {'job-boards.greenhouse.io','boards.greenhouse.io','job-boards.eu.greenhouse.io'}: return 'greenhouse',bits[0]
    if p.hostname=='jobs.lever.co': return 'lever',bits[0]
    if p.hostname=='jobs.ashbyhq.com': return 'ashby',bits[0]
    return None


def employer_page(url,client):
    """Follow visible role/ATS links on a public employer career page only."""
    from .eligibility import title_gate
    page=client.get(url)
    soup=BeautifulSoup(page.html,'html.parser')
    roles=[];boards=set()
    for anchor in soup.find_all('a',href=True):
        href=urljoin(page.url,anchor['href'])
        if not href.startswith(('https://','http://')): continue
        board=board_from_url(href)
        if board: boards.add(board)
        title=anchor.get_text(' ',strip=True)
        if title_gate(title):
            roles.append(Posting(href,title=title,source='Employer career page: '+page.url))
    return roles,boards


# Public starting points, checked afresh; these are not availability claims.
SEED_SOURCES = [
    {'url':'https://careers.cognizant.com/global-en/jobs/?location=Halifax'}
] + [
    {'platform':'greenhouse','board':x} for x in
    ['colabsoftware','coconutsoftware','stackadapt','clio','gitlab','grafanalabs','tailscale','affirm',
     'domains','openmined','nmi','phaidra']
] + [{'platform':'lever','board':x} for x in ['fullscript','pointclickcare','sprypointservices']] + [
    {'platform':'ashby','board':x} for x in
    ['1password','jane','wealthsimple','cohere','lightspeedhq','pencil','procurify']
]


def load_sources(path):
    entries=list(SEED_SOURCES)
    if Path(path).exists(): entries += json.loads(Path(path).read_text(encoding='utf-8'))
    for entry in entries:
        if entry.get('platform') and (entry['platform'] not in {'greenhouse','lever','ashby'} or not re.fullmatch(r'[A-Za-z0-9_-]+',entry.get('board',''))):
            raise ValueError('Invalid employer source platform/board')
        if entry.get('url') and not entry['url'].startswith('https://'):
            raise ValueError('Employer source URL must use HTTPS')
    return entries


def balanced_plan(queries, rotation=0):
    from collections import defaultdict
    groups=defaultdict(list)
    for method,query in queries: groups[method].append((method,query))
    groups['location variants'] += [('location variants',f'("engineering manager" OR "technical program manager" OR "delivery manager") {location} careers')
        for location in ['"remote Canada"','"work from anywhere" Canada','"Nova Scotia"','"Atlantic Canada"','"Halifax"','"Canada eligible" remote']]
    groups['title variants'] += [('title variants',f'"{title}" Canada careers') for title in
        ['Software Development Lead','Engineering Team Lead','Technology Delivery Lead','Portfolio Manager','Transformation Lead']]
    queues=[]
    for values in groups.values():
        offset=rotation % len(values)
        queues.append(values[offset:]+values[:offset])
    offset=rotation % len(queues)
    queues=queues[offset:]+queues[:offset]
    from itertools import zip_longest
    return [item for batch in zip_longest(*queues) for item in batch if item]
