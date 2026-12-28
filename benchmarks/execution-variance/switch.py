"""Validate the quartet sums independently while preserving physical order for estimation."""

from residual import estimate as estimate


# Validate the mirrored schedule and swap the last two labels and counts in each quartet to obtain
# ABBA or BAAB order for the independent sum check.
def normalize(raw):
    lines = []
    for row in raw.splitlines():
        fields = row.split()
        if len(fields) != 18 or fields[0] not in (
            "ABABABABBABABABA",
            "BABABABAABABABAB",
        ):
            raise ValueError("invalid alternating order or count vector")
        order = list(fields[0])
        counts = fields[1:17]
        for i in range(2, 16, 4):
            order[i], order[i + 1] = order[i + 1], order[i]
            counts[i], counts[i + 1] = counts[i + 1], counts[i]
        lines.append(" ".join(["".join(order), *counts, fields[-1]]))
    return "\n".join(lines)
