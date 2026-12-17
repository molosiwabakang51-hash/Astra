"""Reconcile archived public development outputs without re-running inference."""
import argparse
import hashlib
import json
import re
from pathlib import Path
from zipfile import ZipFile


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def audit(path):
    with ZipFile(path) as z:
        require(len(z.namelist()) == len(set(z.namelist())), 'duplicate archive member')
        def raw(name):
            require(z.getinfo(name).file_size <= 16 * 1024 * 1024, 'oversized member')
            return z.read(name)
        def read(name):
            return json.loads(raw(name))
        report, suite, policy = map(read, ('report.json', 'suite.json', 'policy.json'))
        form, config, profile = (report[k] for k in ('form', 'configuration', 'native_profile'))
        require(form in ('A', 'B') and config['adapter_sha256'] is None and config['environment'] == 'host_cpu', 'not a public base host run')
        require(report['official_ai_rating'] is None and report['production_approved'] is False, 'invalid acceptance claim')
        require(sha(raw('suite.json')) == report['suite_sha256'] and sha(raw('policy.json')) == config['policy_sha256'], 'suite/policy digest')
        profile_hash = sha(json.dumps(profile, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode())
        require(policy['native_profile']['sha256'] == profile_hash and profile['binary_sha256'] == config['runtime_sha256'], 'profile binding')
        cases = suite['forms'][form]
        all_cases = suite['forms']['A'] + suite['forms']['B']
        require(len(all_cases) == len({r['id'] for r in all_cases}) == 200, 'form coverage/overlap')
        expected_repeat = [r for source in ('arc', 'boolq') for r in [x for x in cases if x['source'] == source][:5]]
        verified = {}
        peaks = []
        for label, selected in (('base', cases), ('repeat', expected_repeat)):
            meta = read(label + '/execution.json')
            transcript = raw(label + '/private-transcripts.jsonl')
            rss = raw(label + '/sampled-rss.jsonl')
            require(meta['configuration'] == config and meta['native_profile'] == profile and meta['form'] == form and meta['route'] == 'unmodified', 'execution binding')
            require(meta['transcript_sha256'] == sha(transcript) and meta['sampled_rss_sha256'] == sha(rss), 'execution digest')
            lines, observations, grades = transcript.splitlines(keepends=True), rss.splitlines(), read(label + '.json')
            require(len(lines) == len(observations) == len(grades) == len(selected) == meta['attempts'], 'attempt coverage')
            rows = []
            for case, line, obs, grade in zip(selected, lines, observations, grades, strict=True):
                row, obs = json.loads(line), json.loads(obs)
                key, source, expected = (case[k] for k in ('id', 'source', 'expected'))
                labels = ('A', 'B', 'C', 'D') if source == 'arc' else ('YES', 'NO')
                require(source in ('arc', 'boolq') and expected in labels, 'case schema')
                require(row['variant_id'] == label + '-' + key and row['family_id'] == key and obs['variant_id'] == row['variant_id'] and obs['line_sha256'] == sha(line), 'case/RSS binding')
                require(row['native_generated'] is True and row['assisted'] is False and row['expected_turns'] == 1, 'route isolation')
                require(len(row['outputs']) <= 1, 'unexpected outputs')
                x = row['outputs'][0] if row['outputs'] else None
                output = x['text'] if x else ''
                complete = bool(row['outcome'] == 'complete' and x and x['stop'] == 'eos' and not x['truncated'] and output.strip() and not any(t in output for t in ('<|im_start|>', '<|im_end|>', '<think>', '</think>', '<|endoftext|>')))
                fmt = complete and output.strip() in labels
                calculated = dict(id=key, source=source, expected=expected, correct=bool(fmt and output.strip() == expected), complete=complete, format=fmt, tokens=x['tokens'] if x else 0, elapsed_ms=row['elapsed_ms'], output=output, stop=x['stop'] if x else None, failure=row['failure'])
                require(calculated == grade, 'raw/grade discrepancy')
                rows.append(calculated)
                if obs['status'] == 'sampled':
                    peaks.append(obs['observed_peak_rss_bytes'])
            verified[label] = rows
        stable = lambda r: {k: v for k, v in r.items() if k != 'elapsed_ms'}
        index = {r['id']: stable(r) for r in verified['base']}
        replay = all(index[r['id']] == stable(r) for r in verified['repeat'])
        require(replay is True and report['repeat_exact'] is True and report['status'] == 'COMPLETE_PUBLIC_EXTERNAL_FORM', 'replay drift')
        metrics = {}
        for source in ('arc', 'boolq'):
            rows = [r for r in verified['base'] if r['source'] == source]
            require(len(rows) == 50, 'domain coverage')
            m = dict(n=len(rows), correct=sum(r['correct'] for r in rows), complete=sum(r['complete'] for r in rows), format=sum(r['format'] for r in rows), tokens=sum(r['tokens'] for r in rows), elapsed_ms=sum(r['elapsed_ms'] for r in rows))
            require(all(report['results'][source][k] == v for k, v in m.items()), 'summary discrepancy')
            # Diagnostic only: a leading single choice with explanatory text is not strict correctness.
            m['noncompliant_leading_expected'] = sum(not r['format'] and r['complete'] and bool(re.match(r'^' + r['expected'] + r'\.\s', r['output'].strip())) for r in rows)
            metrics[source] = m
        return dict(form=form, archive_sha256=sha(Path(path).read_bytes()), suite_sha256=report['suite_sha256'], profile_sha256=profile_hash, configuration=config, metrics=metrics, sampled_rss_lower_bound_bytes=max(peaks, default=None), replay_exact=True, independent_rating=None)


def reconcile(paths):
    forms = [audit(p) for p in paths]
    require(len(forms) == len({f['form'] for f in forms}), 'duplicate form')
    require(len({f['suite_sha256'] for f in forms}) == 1, 'mismatched suites')
    matched = len(forms) == 2 and forms[0]['configuration'] == forms[1]['configuration'] and forms[0]['profile_sha256'] == forms[1]['profile_sha256']
    return dict(status='AUDITED_PUBLIC_DEVELOPMENT_ONLY', forms=forms, matched_runtime=matched, pooled_score=None, independent_rating=None)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('archives', nargs='+', type=Path)
    args = p.parse_args()
    print(json.dumps(reconcile(args.archives), indent=2, allow_nan=False))
