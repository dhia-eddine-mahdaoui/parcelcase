"""Small offline nearest-neighbour intent classifier. No ticket data leaves the process."""

import re
from collections import Counter
from math import log, sqrt

EXAMPLES = {
    "missing": [
        "My parcel says delivered but it is not here",
        "I checked with my neighbours and the package is missing",
        "The driver marked it delivered. Nothing at my door",
        "I didn't receive my delivery",
        "Where is my order? No updates for days",
        "Tracking hasn't moved in a week. Is my parcel lost?",
        "Order never arrived, please help",
        "My package was delivered to the wrong house",
        "Tracking says it arrived but I can't find it",
        "Can you check my shipment? It is late",
        "Still waiting for my order. Tracking has stopped",
        "The parcel was returned to sender",
        "Delivery failed and the package is missing",
        "Has my order shipped yet?",
    ],
    "damaged": [
        "The item was broken when I opened it",
        "The parcel arrived damaged",
        "My order is cracked and leaking",
        "This was delivered smashed",
    ],
    "returns": [
        "I want to return my order",
        "How do I exchange a size?",
        "Please send me a return label",
        "I would like to send this back",
    ],
    "account": [
        "Cancel my order",
        "Change the shipping address",
        "Update my email",
        "I cannot log in to my account",
        "I need to edit my payment method",
    ],
}
STOP = set(
    "i is a the it for to me can you help my was at do and in of with please this".split()
)


def features(text):
    words = [w for w in re.findall("[a-z]+", text.lower()) if w not in STOP]
    return Counter(words + [a + " " + b for a, b in zip(words, words[1:])])


ROWS = [
    (key, features(line)) for key, examples in EXAMPLES.items() for line in examples
]
DF = Counter(w for _, vector in ROWS for w in vector)


def vector(counts):
    v = {
        w: (1 + log(n)) * (1 + log((len(ROWS) + 1) / (1 + DF[w])))
        for w, n in counts.items()
    }
    norm = sqrt(sum(x * x for x in v.values())) or 1.0
    return {w: x / norm for w, x in v.items()}


INDEX = [(k, vector(counts)) for k, counts in ROWS]


def infer(text):
    q = vector(features(text))
    scores = {k: 0 for k in EXAMPLES}
    for label, v in INDEX:
        scores[label] = max(scores[label], sum(q.get(k, 0) * x for k, x in v.items()))
    top, second = sorted(scores, key=scores.get, reverse=True)[:2]
    clash = any(scores[k] > 0.32 for k in scores if k != top)
    uncertain = scores[top] < 0.23 or scores[top] - scores[second] < 0.06 or clash
    return {
        "label": "uncertain" if uncertain else top,
        "similarity": round(scores[top], 3),
        "signals": sorted(set(q) & set(DF), key=q.get, reverse=True)[:4],
    }
