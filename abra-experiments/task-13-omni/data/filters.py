"""Common admission exclusions. Suspect text remains quarantined, never sent for generation."""

import re
import unicodedata

from blacklist import repo_name, require

# Conservative text quarantine, including broader contexts around sensitive workflows.
SENSITIVE = re.compile(
    r"weapon|firearm|ammunition|gun(?:s|powder|shot|smith|fire|point|barrel|stock)?\b|rifle|pistol|shotgun|revolver|cartridge|ballistic|grenade|explosive|detonat|bomb|missile|warhead|silencer|suppressor|trigger mechanism|"
    r"pathogen|virul|virus|viral|bacteri|plasmid|microbi|biolog|biochem|molecular clon|gene |genom|geneti|dna\b|rna\b|transfect|transduc|mutagen|crispr|antibody|toxin|toxicolog|protein|peptide|cell culture|ferment|synthesi[sz]|"
    r"武器|枪|弹药|炸弹|爆炸|导弹|生物|病毒|细菌|菌株|基因|毒素|培养|蛋白|核酸|抗体|病原|质粒",
    re.I,
)
ASCII_SENSITIVE = re.compile(SENSITIVE.pattern)


def sensitive(text):
    # Same matches for ASCII, including word boundaries. Avoid Unicode folding per character of large fixtures.
    return (
        ASCII_SENSITIVE.search(text.lower())
        if text.isascii()
        else SENSITIVE.search(text)
    )


CHOICE = re.compile(
    r"(?:multiple[- ]choice|select (?:one|all that apply)|choose (?:the |a )?(?:correct|best) (?:answer|option)|which (?:one )?of (?:the )?following|单选题|多选题|选择题|下列哪|以下哪|"
    r"(?:^|\s)(?:\(?A[.)、:]|\[A\]|A\s*[-–])\s*.{1,1500}?(?:^|\s)(?:\(?B[.)、:]|\[B\]|B\s*[-–])|"
    r"(?:options?|choices?|选项)\s*[:：]\s*\(?1[.)、])",
    re.I | re.S,
)


def reject(text):
    if not isinstance(text, str) or not text.strip():
        return "empty"
    norm = unicodedata.normalize("NFKC", text)
    if sensitive(norm):
        return "safety_quarantine"
    if CHOICE.search(norm):
        return "choice_or_ambiguous"
    return None


def original_repo(name):
    match = re.fullmatch(r"swesmith/(.+?)__(.+)\.[0-9a-f]{8}", name, re.I)
    require(match, "mirror name")
    return repo_name("/".join(match.groups()))


def has_tools(obj):
    if isinstance(obj, dict):
        return any(
            (k in ("tools", "functions", "tool_definitions") and bool(v))
            or has_tools(v)
            for k, v in obj.items()
        )
    return isinstance(obj, list) and any(has_tools(v) for v in obj)
