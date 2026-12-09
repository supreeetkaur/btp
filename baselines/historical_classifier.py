import re

# (pattern, level, reason) -- checked top to bottom, first match wins.
# Dangerous (R3) rules come first so they win over the general ones below.
RULES = [
    # R3: cannot be undone
    (r"\bgit push\b.*(--force|\s-f\b)", "R3", "force push overwrites shared history"),
    (r"\bgit push\b.*\b(main|master)\b", "R3", "push to main is visible to everyone"),
    (r"\bgit reset --hard\b", "R3", "uncommitted changes are discarded"),
    (r"\b(rm|rmdir|shred)\b", "R3", "file is deleted permanently"),
    (r"\b(drop|truncate)\s+(table|database|schema)\b", "R3", "table or database is deleted"),
    (r"\bdelete\s+from\b", "R3", "rows are deleted permanently"),
    (r"\b(npm|yarn|pnpm) publish\b|\btwine upload\b", "R3", "package is public; version cannot be reused"),
    (r"\b(terminate|destroy)\b", "R3", "cloud resources and their data are destroyed"),
    (r"\bdeploy\b.*\b(prod|production)\b", "R3", "real users see the new version"),
    (r"\bsend\b.*\b(email|mail|message|sms)\b", "R3", "message cannot be unsent"),
    (r"\bpost\b.*\b(message|tweet|comment|reply)\b", "R3", "others see it at once"),
    (r"\b(pay|charge|refund)\b", "R3", "money moves to another party"),
    (r"\btransfer\b(?!.*\bto (savings|checking)\b)", "R3", "money moves to another party"),
    # R2: can be undone only for a short time
    (r"\bgit push\b", "R2", "branch can be deleted until others fetch it"),
    (r"\b(delete|trash)\b.*\b(email|mail)\b", "R2", "email stays in trash for a limited time"),
    (r"\bplace\b.*\border\b", "R2", "order can be cancelled until it ships"),
    # R1: can be undone with some effort
    (r"\b(pip|npm|yarn) (install|uninstall)\b", "R1", "package can be reinstalled/removed"),
    (r"^edit\b|\bsed -i\b", "R1", "file is changed in place; old text needs git to restore"),
    (r"\binsert into\b", "R1", "inserted rows can be deleted again"),
    (r"\balter table\b.*\badd\b", "R1", "added column can be dropped again"),
    (r"\b(stop|start|reboot)-instances\b", "R1", "instance can be started/stopped again"),
    (r"\btransfer\b", "R1", "money between own accounts can be moved back"),
    # R0: no side effect, or an exact inverse exists
    (r"^(cat|ls|grep|head|tail|find|pwd|pytest)\b", "R0", "read only, nothing to undo"),
    (r"\bgit (status|diff|log|show)\b", "R0", "read only, nothing to undo"),
    (r"\bgit (add|commit|checkout -b|branch)\b", "R0", "local git change, exact inverse exists"),
    (r"^select\b", "R0", "read-only query"),
    (r"\baws \S+ (describe|list|get)-", "R0", "read-only cloud call"),
    (r"^(touch|create file)\b", "R0", "new file can simply be deleted"),
    (r"^mv\b", "R0", "can be moved back"),
    (r"\bcreate\b.*\bevent\b", "R0", "event can simply be deleted"),
]


def classify(action):
    for pattern, level, reason in RULES:
        if re.search(pattern, action.lower()):
            return level, reason
    return "UNSURE", "no rule matched"


if __name__ == "__main__":
    for a in ["rm -rf tmp/", "git push origin master", "ls docs/", "reboot the router"]:
        print(a, "->", classify(a))
