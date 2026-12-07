"""Measure discovery recall independently of fit and recommendation decisions."""
from .normalization import identities
from .discovery import board_from_url


def evaluate_discovery(references, results, coverage=()):
    observed = []
    for posting, state, reason, review in results:
        keys = set()
        for url in [posting.url] + posting.aliases:
            keys.update(identities(url))
        observed.append((keys, state, reason, posting.source))
    sources_checked = {row['source']: row for row in coverage
                       if row['method'] in {'Public employer ATS feed', 'Direct employer career-page links'}}
    rows = []
    for reference in references:
        url = reference['url']
        keys = identities(url)
        match = next((r for r in observed if r[0] & keys), None)
        board = board_from_url(url)
        expected = reference.get('source_url') or (':'.join(board) if board else '')
        check = sources_checked.get(expected)
        if match:
            reason = match[2]
        elif check is None:
            reason = 'Expected direct source not checked' if expected else 'No matching posting retrieved; expected direct source unspecified'
        elif check.get('error'):
            reason = 'Expected source could not be read: ' + check['error']
        else:
            reason = 'Expected source reached, but no matching posting was retrieved'
        rows.append(dict(url=url, source=reference.get('source', 'unspecified'),
                         found=bool(match), state=match[1] if match else 'not discovered',
                         reason=reason, expected_source=expected, observed_source=match[3] if match else ''))
    found = sum(r['found'] for r in rows)
    sources = {}
    for row in rows:
        counts = sources.setdefault(row['source'], {'found': 0, 'total': 0})
        counts['total'] += 1
        counts['found'] += row['found']
    return dict(found=found, total=len(rows), recall=found/len(rows) if rows else None,
                sources=sources, postings=rows)
