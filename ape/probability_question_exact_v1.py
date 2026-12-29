"""Explicit exact-rational question semantics review. No source reads or jobs.

The v2 question consumer remains unchanged; this module cannot mint a legacy
preview/confirmation or an actual forecast. The exact witness accepts only
explicit normalized decimal lexemes (or exact int/Fraction), not float values
whose source precision has already been lost. A finite lexical decimal is not
proof of physical measurement resolution or historical availability.
"""
from __future__ import annotations
import argparse
from fractions import Fraction
import json
import re
from . import probability_question_v2 as legacy
from .core import fingerprint

SCHEMA="APE.ExactNumericQuestionReview.v1"
SEMANTICS="EXACT_RATIONAL_NORMALIZED_DECIMAL_V1"


def _exact_span(text,variable,aggregation):
    if type(text) is not str or not 1<=len(text)<=1200:
        return None,"INVALID_INPUT"
    try:
        return legacy._cmp_parse(text,variable,aggregation,with_span=True,exact=True)
    except (ValueError,OverflowError,TypeError):
        return None,"INVALID_NUMERIC_THRESHOLD"


def parse_exact_comparison(text,variable,aggregation):
    """Exact rational comparator for a complete normalized threshold fragment.

    Unlike the internal span extractor, reject unconsumed words (notably open
    endpoints); a compound or arbitrary natural-language question belongs to
    the legacy certified full-question parser before exact review.
    """
    value,reason=_exact_span(text,variable,aggregation)
    if reason:return None,reason
    start,end=value[4:]
    if (text[:start]+text[end:]).strip(" .?!,;:"):
        return None,"UNCONSUMED_SEMANTIC_QUALIFIER"
    return value[:4],None

def _rational(value):
    return {"numerator":str(value.numerator),"denominator":str(value.denominator)} if value is not None else None


def _fraction(value):
    if value is None:return None
    return Fraction(int(value["numerator"]),int(value["denominator"]))


def review(question):
    """Bind original text and legacy preview to a separate review-only event.

    Require legacy full-consumption semantics first; unsupported open/mixed
    ranges, conditions and reserved ERA5 route do not become executable here.
    An exact reversal or negative amount masked by float collapse is refused.
    """
    if type(question) is not str or not 1<=len(question)<=1200:
        raise ValueError("invalid question")
    before=legacy.preview_question(question)
    event=before["event"]
    body={"schema":SCHEMA,"semantics":SEMANTICS,"question":question,
          "legacy_preview_id":before["preview_id"],"legacy_status":before["status"],
          "legacy_event":event,"exact_event":None,"exact_event_id":None,
          "status":"UNSUPPORTED","reason":before["reason"],
          "authority":"READ_ONLY_EXACT_REVIEW","probability":None,"job":None,"confirmation_id":None,
          "source_resolution_verified":False}
    if before["status"]=="PARSED":
        if event["place"]=="HCMC_ERA5_GRID":
            body["reason"]="GRID_SCOPE_UNCHANGED"
        elif event["aggregation"] not in ("daily","sum","count","consecutive"):
            body["reason"]="AGGREGATION_UNSUPPORTED"
        else:
            text=legacy._canonical_question_phrases(legacy.norm(question))
            # Exactly the bounded normalization used by V2, dates/horizon are
            # not measurements; comparison requires an explicit unit.
            text=re.sub(legacy.DATE," ",text)
            text=re.sub(legacy.WEEK," ",text)
            span,reason=_exact_span(text,event["variable"],event["aggregation"])
            exact=span[:4] if span is not None else None
            if reason:
                body.update(status="EXACT_REFUSED",reason=reason)
            else:
                op,lo,hi,unit=exact
                if (op,unit)!=(event["comparison"],event["unit"]):
                    body.update(status="EXACT_REFUSED",reason="COMPARISON_BINDING_MISMATCH")
                else:
                    canonical={**event,"threshold":_rational(lo),"upper":_rational(hi)}
                    body.update(status="REVIEW_ONLY",reason=None,exact_event=canonical,
                                exact_event_id=fingerprint({"semantics":SEMANTICS,"event":canonical}))
    return {**body,"review_id":fingerprint(body)}


def validate_review(receipt):
    if type(receipt) is not dict or type(receipt.get("question")) is not str:
        raise ValueError("invalid exact review")
    expected=review(receipt["question"])
    if fingerprint(receipt)!=fingerprint(expected):
        raise ValueError("stale or changed exact review")
    return expected


def _measurement(value):
    if type(value) is int or type(value) is Fraction:return Fraction(value)
    if type(value) is str and 1<=len(value)<=1200 and re.fullmatch(legacy.NUM,value):
        return Fraction(value.replace(",","."))
    raise ValueError("measurement must be an explicit exact normalized decimal, not float/bool/nonfinite")


def compare_exact(value,op,threshold,upper=None):
    """Pure comparison; caller supplies exact normalized value and threshold."""
    x=_measurement(value);t=_measurement(threshold)
    u=_measurement(upper) if upper is not None else None
    if op not in (">",">=","<","<=","==","between"):
        raise ValueError("unknown comparison")
    if (op=="between")!=(u is not None) or u is not None and t>u:
        raise ValueError("invalid interval")
    return legacy.compare(x,op,t,u)


def witness_label(receipt,normalized_values,*,source_unit):
    """Research-only label from explicit lexemes, not source adapter or scorer.

    Must supply one value per target day in order, even for count/consecutive;
    missing input abstains. Never silently convert floats using str(float).
    """
    r=validate_review(receipt)
    if r["status"]!="REVIEW_ONLY":raise ValueError("exact event not available")
    e=r["exact_event"]
    if source_unit!=e["unit"]:raise ValueError("source unit mismatch")
    if type(normalized_values) not in (list,tuple) or len(normalized_values)!=e["horizon"]:
        raise ValueError("exact witness requires full target window")
    if any(x is None for x in normalized_values):return None
    vals=[_measurement(x) for x in normalized_values]
    if e["variable"] in ("solar","precipitation") and any(x<0 for x in vals):
        raise ValueError("negative physical measurement")
    op=e["comparison"];lo=_fraction(e["threshold"]);hi=_fraction(e["upper"])
    if e["aggregation"]=="sum":return int(compare_exact(sum(vals),op,lo,hi))
    bits=[int(compare_exact(x,op,lo,hi)) for x in vals]
    if e["aggregation"]=="daily":return bits[0]
    if e["aggregation"]=="count":return int(compare_exact(sum(bits),e["count_comparison"],e["count"]))
    run=longest=0
    for bit in bits:
        run=run+1 if bit else 0;longest=max(longest,run)
    return int(compare_exact(longest,e["count_comparison"],e["count"]))


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--question",required=True)
    a=p.parse_args(argv)
    print(json.dumps(review(a.question),ensure_ascii=True,sort_keys=True))


if __name__=="__main__":main()
