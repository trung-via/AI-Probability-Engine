"""P148–149 offline-only shadow fixtures; no ledger, clock, IO, or live forecasts."""
from .core import canonical_json, fingerprint, timestamp
from .prospective import verify_forecast_manifest, reconcile_manifest
from .forecast_contract import digest, fields, identifier, integer

VERSIONS = ('V2', 'V3')
MODE = 'SYNTHETIC_OFFLINE_NO_TIMESTAMP_AUTHORITY'


def _utc(s):
    if type(s) is not str or not s.endswith(('Z', '+00:00')):
        raise ValueError('explicit UTC required')
    d = timestamp(s)
    return d, d.isoformat().replace('+00:00', 'Z')


def freeze_shadow(engine, manifest, *, simulated_observed_at):
    """Seal one existing manifest as a synthetic fixture commitment only."""
    if engine not in VERSIONS:
        raise ValueError('unsupported shadow engine')
    m = verify_forecast_manifest(manifest)
    seen, seen_text = _utc(simulated_observed_at)
    if not _utc(m['issued_at'])[0] <= seen < min(_utc(r['target_start'])[0] for r in m['targets']):
        raise ValueError('simulated receipt must follow issue and precede every target')
    body = {'version':'APE.ShadowFixture.v1', 'mode':MODE, 'engine':engine,
            'simulated_observed_at':seen_text, 'external_timestamp_verified':False,
            'manifest':m}
    return {**body, 'shadow_sha256':fingerprint(body)}


def verify_shadow(value, *, expected_sha256):
    """Require a caller-pinned original; hash integrity alone isn't time evidence."""
    digest(expected_sha256)
    fields(value, ('version','mode','engine','simulated_observed_at','external_timestamp_verified','manifest','shadow_sha256'))
    rebuilt = freeze_shadow(value['engine'], value['manifest'], simulated_observed_at=value['simulated_observed_at'])
    if canonical_json(value) != canonical_json(rebuilt) or rebuilt['shadow_sha256'] != expected_sha256:
        raise ValueError('shadow commitment differs from frozen pin')
    return rebuilt


def assess_shadow(value, *, expected_sha256, as_of, observations):
    """Read synthetic availability rows as of a fixed clock; never access real outcomes.

    Observations already supplied by a fixture: target_id, label (or None),
    revision (nonnegative int), available_at, source_sha256. Exact duplicates
    coalesce; conflicting revision identities and impossible chronology reject.
    Future-available rows do not influence the as-of receipt.
    """
    shadow = verify_shadow(value, expected_sha256=expected_sha256)
    m = shadow['manifest']; now, now_text = _utc(as_of)
    if now < _utc(shadow['simulated_observed_at'])[0]:
        raise ValueError('assessment clock before synthetic receipt')
    if type(observations) is not list or len(observations) > 100_000:
        raise ValueError('bounded synthetic observation list required')
    targets = {r['target_id']:r for r in m['targets']}
    if now <= max(_utc(r['target_end'])[0] for r in targets.values()):
        body = {'mode':MODE, 'shadow_sha256':expected_sha256,'as_of':now_text,
                'state':'NOT_DUE','resolved_count':0,'unknown_count':len(targets),
                'admitted':[], 'reconciliation':None}
        return {**body,'assessment_sha256':fingerprint(body)}
    by_revision = {}
    for row in observations:
        fields(row, ('target_id','label','revision','available_at','source_sha256'))
        ident = identifier(row['target_id']); rev = integer(row['revision'],0,2**31-1)
        if ident not in targets:
            raise ValueError('foreign target')
        when, when_text = _utc(row['available_at'])
        if when > now:
            continue
        if when <= _utc(targets[ident]['target_end'])[0]:
            raise ValueError('label marked available before target completed')
        digest(row['source_sha256'])
        normalized = dict(row,available_at=when_text)
        key = (ident,rev)
        if key in by_revision and canonical_json(by_revision[key]) != canonical_json(normalized):
            raise ValueError('conflicting revision identity')
        by_revision[key] = normalized
    latest = {}
    ordered = sorted(by_revision.items())
    for (ident,rev), row in ordered:
        if ident in latest and _utc(row['available_at'])[0] < _utc(latest[ident]['available_at'])[0]:
            raise ValueError('revision availability reverses chronology')
        latest[ident] = row
    admitted = [latest[k] for k in sorted(latest)]
    labels = [{'target_id':r['target_id'], 'label':latest.get(r['target_id'],{}).get('label')} for r in m['targets']]
    outcome_source = fingerprint({'mode':MODE,'as_of':now_text,'admitted':admitted})
    rec = reconcile_manifest(m, {'reconciled_at':now_text,'source_sha256':outcome_source,'targets':labels})
    # Keep the incumbent score calculation, but never export its native pilot
    # receipt: a detached receipt would be admitted to the actual M12 dashboard.
    native = rec['receipt']
    projection = {'mode':MODE, 'native_reconciliation_sha256':rec['reconciliation_sha256'],
                  'native_receipt_sha256':native['receipt_sha256'],
                  'resolved_count':rec['resolved_count'], 'unknown_count':rec['unknown_count'],
                  'paired_count':native['paired_count'], 'adverse_count':native['adverse_count'],
                  'scores':native['scores'], 'paired_bootstrap_ci':native['paired_bootstrap_ci']}
    body = {'mode':MODE,'shadow_sha256':expected_sha256,'as_of':now_text,
            'state':'RECONCILED_FIXTURE','resolved_count':rec['resolved_count'],
            'unknown_count':rec['unknown_count'],'admitted':admitted,'reconciliation':projection}
    return {**body,'assessment_sha256':fingerprint(body)}


def compare_shadows(v2,v3,*,v2_sha256,v3_sha256,as_of,observations):
    """Same synthetic targets and baseline, separate model/hash; no promotion."""
    a=verify_shadow(v2,expected_sha256=v2_sha256); b=verify_shadow(v3,expected_sha256=v3_sha256)
    ma,mb=a['manifest'],b['manifest']
    if (a['engine'],b['engine']) != VERSIONS or ma['model_sha256']==mb['model_sha256']:
        raise ValueError('separate V2 and V3 model commitments required')
    for k in ('kind','cutoff','issued_at','protocol_sha256','baseline_sha256','source_sha256'):
        if ma[k]!=mb[k]: raise ValueError('common comparison context mismatch')
    shape='epsilon' if ma['kind']=='binary' else 'quantiles'
    if ma[shape]!=mb[shape] or [{k:v for k,v in r.items() if k!='candidate'} for r in ma['targets']] != [{k:v for k,v in r.items() if k!='candidate'} for r in mb['targets']]:
        raise ValueError('common target or baseline mismatch')
    ra=assess_shadow(a,expected_sha256=v2_sha256,as_of=as_of,observations=observations)
    rb=assess_shadow(b,expected_sha256=v3_sha256,as_of=as_of,observations=observations)
    if (ra['state'],ra['admitted'],ra['resolved_count'],ra['unknown_count']) != (rb['state'],rb['admitted'],rb['resolved_count'],rb['unknown_count']):
        raise ValueError('incompatible assessment cohorts')
    body={'mode':MODE,'v2':ra,'v3':rb,'disposition':'OFFLINE_FIXTURE_ONLY_NO_PROMOTION'}
    return {**body,'comparison_sha256':fingerprint(body)}

