"""
scrapers/email_finder.py - Finds likely email addresses for property owners.

THE BIG IDEA (ELI5):
We can't just look up someone's email in a phone book. But we CAN:
1. GUESS what their email probably is (john.smith@gmail.com, jsmith@yahoo.com, etc.)
2. CHECK if those guesses are real using free tricks:
   - Gravatar: "Has anyone made a profile picture with this email?"
   - SMTP:    "Hey Gmail, does this mailbox actually exist?"

Think of it like this:
- You know your friend's name is "John Smith" and he lives in Orlando.
- You know most people use Gmail, Yahoo, or Outlook.
- You know most people name their email firstname.lastname or firstinitial+lastname.
- So you try john.smith@gmail.com, jsmith@gmail.com, johnsmith@yahoo.com...
- Then you CHECK each guess: "Is this a real mailbox? Does anyone use it?"
- The ones that pass the check? Those are your leads.

PYTHON CONCEPTS COVERED:
- hashlib: Creating MD5 hashes (a fingerprint of text)
- smtplib: Talking to email servers directly
- dns.resolver: Looking up mail server addresses
- itertools.product: Generating all combinations of two lists
- Scoring/ranking: Assigning points to sort results by likelihood
"""

import hashlib   # Creates "fingerprints" (hashes) of strings
import logging
import re
import smtplib   # Lets us talk directly to email servers
import socket    # Low-level network connections (for timeouts)

import requests  # For checking Gravatar

# Try to import dns.resolver for MX lookups; not critical if missing
try:
    import dns.resolver
    HAS_DNS = True
except ImportError:
    HAS_DNS = False

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

logger = logging.getLogger(__name__)


# =============================================================================
# EMAIL PATTERNS - ranked by how common they are in real life
# =============================================================================
# Studies of millions of email addresses show these patterns (most to least common).
# Each pattern is a function that takes (first, last) and returns the local part
# (the bit before the @).
#
# WHAT IS A LAMBDA?
# A lambda is a tiny one-line function. These two are identical:
#     double = lambda x: x * 2
#     def double(x): return x * 2
# We use lambdas here because each pattern is so simple it doesn't need
# a full function definition.

EMAIL_PATTERNS = [
    # Pattern                                    Example for "John Smith"
    ("first.last",   lambda f, l: f"{f}.{l}"),           # john.smith
    ("firstlast",    lambda f, l: f"{f}{l}"),             # johnsmith
    ("first_last",   lambda f, l: f"{f}_{l}"),            # john_smith
    ("flast",        lambda f, l: f"{f[0]}{l}"),          # jsmith
    ("firstl",       lambda f, l: f"{f}{l[0]}"),          # johns
    ("f.last",       lambda f, l: f"{f[0]}.{l}"),         # j.smith
    ("first",        lambda f, l: f),                     # john
    ("last.first",   lambda f, l: f"{l}.{f}"),            # smith.john
    ("lastfirst",    lambda f, l: f"{l}{f}"),             # smithjohn
    ("lastf",        lambda f, l: f"{l}{f[0]}"),          # smithj
    ("last_first",   lambda f, l: f"{l}_{f}"),            # smith_john
    ("last",         lambda f, l: l),                     # smith
    ("f_last",       lambda f, l: f"{f[0]}_{l}"),         # j_smith
    ("first.l",      lambda f, l: f"{f}.{l[0]}"),         # john.s
]

# How likely each pattern is (points). Higher = more common in the real world.
# These weights are based on published email pattern frequency studies.
PATTERN_SCORES = {
    "first.last":  100,   # By far the most common pattern
    "firstlast":    85,
    "first_last":   70,
    "flast":        65,   # Very common for people with long first names
    "firstl":       50,
    "f.last":       45,
    "first":        30,   # Risky - "john@gmail" could be anyone
    "last.first":   25,
    "lastfirst":    20,
    "lastf":        15,
    "last_first":   15,
    "last":         10,
    "f_last":       10,
    "first.l":      10,
}

# The email providers most people use, ranked by market share.
# We try the most popular ones first (more likely to be right).
COMMON_PROVIDERS = [
    ("gmail.com",    40),   # ~30-40% of personal email
    ("yahoo.com",    25),   # ~20-25%
    ("outlook.com",  15),   # ~10-15%
    ("hotmail.com",  10),   # Older but still widely used
    ("aol.com",       8),   # Skews older demographic (relevant for homeowners!)
    ("icloud.com",    5),   # Apple users
    ("comcast.net",   4),   # Common in FL (cable internet customers)
    ("bellsouth.net", 3),   # Common in southeastern US
    ("att.net",       3),   # AT&T customers
    ("mail.com",      2),
]


class EmailFinder:
    """
    Generates and verifies likely email addresses for a person.

    ELI5 HOW IT WORKS:
    1. Take a name like "John Smith" in "Orlando, FL"
    2. Make a list of guesses:
       - john.smith@gmail.com (most likely)
       - john.smith@yahoo.com
       - jsmith@gmail.com
       - johnsmith@outlook.com
       - ... (about 140 total combinations)
    3. Give each guess a SCORE based on:
       - How common that email pattern is (first.last = very common)
       - How popular that email provider is (gmail = very popular)
    4. CHECK the top guesses to see if they're real:
       - Gravatar check: Does someone have a profile picture with this email?
       - SMTP check: Does the email server say this mailbox exists?
    5. Return the best verified match, or the highest-scored guess if
       nothing could be verified.
    """

    def __init__(self):
        # Cache of SMTP verification results so we don't re-check the same email
        self._smtp_cache = {}
        # Cache of Gravatar results
        self._gravatar_cache = {}

    def find_email(self, owner_name, city="Orlando", state="FL"):
        """
        Finds the most likely email address for a person.

        This is the main method you call. It does everything:
        generate candidates, score them, verify the top ones.

        Args:
            owner_name: Full name like "John Smith"
            city: Their city (not used for email, but logged for context)
            state: Their state

        Returns:
            str: Best email found, or empty string if name can't be processed.
                 Format: "john.smith@gmail.com (score: 140, verified: gravatar)"
                 or just "john.smith@gmail.com" if unverified
        """
        if not owner_name:
            return ""

        # Skip businesses - can't guess personal emails for "ABC Holdings LLC"
        if self._is_business_name(owner_name):
            logger.debug(f"'{owner_name}' is a business, skipping email lookup")
            return ""

        first, last = self._parse_name(owner_name)
        if not first or not last:
            logger.debug(f"Could not parse name: '{owner_name}'")
            return ""

        logger.info(f"Finding email for: {first} {last} ({city}, {state})")

        # Step 1: Generate all candidate emails with scores
        candidates = self._generate_candidates(first, last)
        logger.info(f"  Generated {len(candidates)} candidate emails")

        # Step 2: Verify the top candidates (only check the most likely ones
        # to avoid hammering email servers)
        top_candidates = candidates[:20]  # Only verify top 20 by score
        best_email = self._verify_and_rank(top_candidates)

        if best_email:
            logger.info(f"  Best email for {owner_name}: {best_email}")
        else:
            # If nothing verified, return the highest-scored unverified guess
            best_email = candidates[0]["email"] if candidates else ""
            if best_email:
                logger.info(f"  Best guess (unverified) for {owner_name}: {best_email}")

        return best_email

    def find_all(self, properties):
        """
        Runs email finding on a list of property records.

        Like the skip tracer's trace_all(), this loops through every property
        and tries to find an email for the owner.

        Args:
            properties: list[dict] with 'owner_name' fields

        Returns:
            list[dict]: Same list with 'email' field filled where possible
        """
        total = len(properties)
        found = 0

        logger.info(f"Starting email finder for {total} properties...")

        for i, prop in enumerate(properties):
            name = prop.get("owner_name", "")
            city = prop.get("city", "Orlando")
            state = prop.get("state", "FL")

            # Skip if we already have an email
            if prop.get("email"):
                continue

            email = self.find_email(name, city, state)
            if email:
                prop["email"] = email
                found += 1

            # Progress update every 10 records
            if (i + 1) % 10 == 0:
                logger.info(f"  Progress: {i+1}/{total} processed, {found} emails found")

        logger.info(f"Email finder complete: found {found}/{total} emails")
        return properties

    def _generate_candidates(self, first, last):
        """
        Generates all possible email combinations and scores them.

        WHAT THIS DOES (ELI5):
        Imagine you have a list of 14 name patterns and 10 email providers.
        We combine EVERY pattern with EVERY provider:
            14 patterns x 10 providers = 140 candidate emails

        Then we score each one:
            score = pattern_popularity + provider_popularity

        So "john.smith@gmail.com" gets:
            score = 100 (first.last is most common) + 40 (gmail is most popular) = 140

        And "smith@mail.com" gets:
            score = 10 (last only is rare) + 2 (mail.com is rare) = 12

        We sort by score so the most likely emails are first.

        Args:
            first: First name (lowercase)
            last: Last name (lowercase)

        Returns:
            list[dict]: Sorted list of {"email": str, "score": int, "pattern": str}
        """
        first = first.lower().strip()
        last = last.lower().strip()

        # Remove any non-alpha characters from names (hyphens, apostrophes, etc.)
        # "O'Brien" -> "obrien", "Smith-Jones" -> "smithjones"
        first_clean = re.sub(r"[^a-z]", "", first)
        last_clean = re.sub(r"[^a-z]", "", last)

        if not first_clean or not last_clean:
            return []

        candidates = []

        # Generate every combination of pattern + provider
        for pattern_name, pattern_func in EMAIL_PATTERNS:
            try:
                local_part = pattern_func(first_clean, last_clean)
            except (IndexError, Exception):
                continue  # Skip if name is too short for this pattern

            pattern_score = PATTERN_SCORES.get(pattern_name, 5)

            for provider, provider_score in COMMON_PROVIDERS:
                email = f"{local_part}@{provider}"
                total_score = pattern_score + provider_score

                candidates.append({
                    "email": email,
                    "score": total_score,
                    "pattern": pattern_name,
                    "provider": provider,
                    "verified_by": None,
                })

        # Sort by score descending (highest first)
        # The key= parameter tells sorted() what to sort BY.
        # lambda c: c["score"] means "use the 'score' value from each dict"
        candidates.sort(key=lambda c: c["score"], reverse=True)

        return candidates

    def _verify_and_rank(self, candidates):
        """
        Verifies top email candidates using free methods.

        VERIFICATION METHODS (all free, no API keys):

        1. GRAVATAR CHECK (most reliable free method):
           Gravatar is a service that links profile pictures to email addresses.
           Millions of people use it (WordPress, GitHub, StackOverflow, etc.)
           We hash the email with MD5 and ask Gravatar "do you have a picture
           for this hash?" If yes -> someone DEFINITELY uses this email.

        2. SMTP CHECK (sometimes works):
           We connect directly to the email provider's server and ask
           "does this mailbox exist?" Some servers answer honestly, some
           don't. Gmail says "yes" to everything (to prevent spammers from
           guessing emails). Yahoo and others are more honest.

        Args:
            candidates: list[dict] of email candidates to verify

        Returns:
            str: Best verified email, or empty string if nothing verified
        """
        best_verified = None
        best_score = -1

        for candidate in candidates:
            email = candidate["email"]

            # --- Check 1: Gravatar ---
            # This is the GOLD STANDARD for free verification.
            # If Gravatar has a profile for this email, it's REAL.
            if self._check_gravatar(email):
                candidate["verified_by"] = "gravatar"
                # Gravatar match is worth a huge score bonus
                boosted_score = candidate["score"] + 200
                if boosted_score > best_score:
                    best_score = boosted_score
                    best_verified = email
                logger.info(f"    GRAVATAR HIT: {email} (score: {boosted_score})")
                # Gravatar is very reliable, so we could stop here
                # but let's check a few more in case there's an even
                # higher base score with a Gravatar match

            # --- Check 2: SMTP verification ---
            # Only try SMTP for providers that give honest answers.
            # Gmail ALWAYS says "yes" so we skip it (wastes time).
            provider = candidate.get("provider", "")
            if provider not in ("gmail.com", "icloud.com"):
                smtp_result = self._check_smtp(email)
                if smtp_result == "exists":
                    candidate["verified_by"] = (
                        candidate.get("verified_by") or "smtp"
                    )
                    boosted_score = candidate["score"] + 100
                    if boosted_score > best_score:
                        best_score = boosted_score
                        best_verified = email
                    logger.info(f"    SMTP HIT: {email} (score: {boosted_score})")

        return best_verified or ""

    def _check_gravatar(self, email):
        """
        Checks if an email has a Gravatar profile (free, no API key needed).

        HOW GRAVATAR WORKS (ELI5):
        Gravatar is like a phone book for profile pictures. When you sign up
        for WordPress, GitHub, or tons of other sites, they ask Gravatar
        "does this person have a profile picture?" using the email's MD5 hash.

        An MD5 hash is like a fingerprint for text. "john.smith@gmail.com"
        always produces the same hash: "abc123def456..." It's a one-way
        street - you can't reverse the hash back to the email.

        We ask Gravatar: "show me the picture for hash XYZ."
        - If they return a picture (HTTP 200) -> the email is REAL
        - If they return "not found" (HTTP 404) -> no one uses this email
          on any Gravatar-connected site

        WHY THIS IS GREAT:
        - 100% free, no API key, no rate limit problems
        - If someone has a Gravatar, they DEFINITELY use that email
        - Millions of WordPress/GitHub/StackOverflow users have Gravatars
        - It works even if we can't verify via SMTP

        Args:
            email: Email address to check

        Returns:
            bool: True if a Gravatar profile exists for this email
        """
        # Check cache first (avoid re-checking same email)
        if email in self._gravatar_cache:
            return self._gravatar_cache[email]

        try:
            # Step 1: Create the MD5 hash of the lowercase email
            # .encode() converts the string to bytes (MD5 needs bytes)
            # .hexdigest() converts the hash to a readable hex string
            email_hash = hashlib.md5(email.lower().strip().encode()).hexdigest()

            # Step 2: Ask Gravatar for this hash
            # d=404 means "return a 404 error if no profile exists"
            # (by default Gravatar returns a generic silhouette image)
            url = f"https://www.gravatar.com/avatar/{email_hash}?d=404&s=1"

            response = requests.head(url, timeout=5)

            # HTTP 200 = profile exists = email is real
            # HTTP 404 = no profile = can't confirm
            result = response.status_code == 200
            self._gravatar_cache[email] = result
            return result

        except Exception as e:
            logger.debug(f"Gravatar check failed for {email}: {e}")
            self._gravatar_cache[email] = False
            return False

    def _check_smtp(self, email):
        """
        Checks if a mailbox exists by asking the email server directly.

        HOW SMTP VERIFICATION WORKS (ELI5):
        Imagine you walk up to the post office and ask:
        "Hey, does John Smith have a mailbox here?"
        The clerk might say "Yes" or "No, never heard of them."

        That's exactly what we do, but with email servers:
        1. We look up which server handles mail for "yahoo.com"
           (this is called an MX record - Mail Exchange)
        2. We connect to that server
        3. We say "I want to send a letter to john.smith@yahoo.com"
        4. The server says "250 OK" (mailbox exists) or "550 no such user"

        IMPORTANT CAVEATS:
        - Gmail ALWAYS says "250 OK" even for fake addresses (anti-spam measure)
        - Some servers block this technique entirely
        - We never actually SEND an email - we just ask if the box exists
        - This is a well-known, legitimate email verification technique

        Args:
            email: Email address to check

        Returns:
            str: "exists", "not_found", or "unknown"
        """
        # Check cache
        if email in self._smtp_cache:
            return self._smtp_cache[email]

        try:
            # Split email into local part and domain
            # "john.smith@yahoo.com" -> local="john.smith", domain="yahoo.com"
            local, domain = email.rsplit("@", 1)

            # Look up the MX (Mail Exchange) record for the domain
            # This tells us which server handles email for yahoo.com
            mx_host = self._get_mx_host(domain)
            if not mx_host:
                self._smtp_cache[email] = "unknown"
                return "unknown"

            # Connect to the mail server and ask if the mailbox exists
            # We use a short timeout so we don't hang forever
            smtp = smtplib.SMTP(timeout=10)
            smtp.connect(mx_host, 25)

            # EHLO is how we introduce ourselves to the server
            # (like saying "Hello, I'm mail.example.com")
            smtp.ehlo("verify.example.com")

            # MAIL FROM tells the server who the (fake) sender is
            smtp.mail("verify@example.com")

            # RCPT TO asks "can I send to this address?"
            # THIS is the key step - the server's response tells us
            # if the mailbox exists
            code, message = smtp.rcpt(email)

            smtp.quit()

            # 250 = "OK, that mailbox exists"
            # 550 = "No such user"
            # Anything else = unclear
            if code == 250:
                self._smtp_cache[email] = "exists"
                return "exists"
            elif code == 550:
                self._smtp_cache[email] = "not_found"
                return "not_found"
            else:
                self._smtp_cache[email] = "unknown"
                return "unknown"

        except Exception as e:
            logger.debug(f"SMTP check failed for {email}: {e}")
            self._smtp_cache[email] = "unknown"
            return "unknown"

    def _get_mx_host(self, domain):
        """
        Looks up the mail server (MX record) for a domain.

        WHAT IS AN MX RECORD? (ELI5)
        When you send an email to john@yahoo.com, your email app needs to
        know which server to deliver it to. It's like asking the phone book:
        "What's the address of Yahoo's post office?"

        The answer is an MX (Mail Exchange) record in DNS. For yahoo.com,
        the MX record points to something like "mta5.am0.yahoodns.net".

        Args:
            domain: The email domain (e.g., "yahoo.com")

        Returns:
            str or None: The mail server hostname, or None if lookup fails
        """
        # Hardcoded MX records for common providers.
        # Used as a fallback if DNS lookups fail (firewalls, sandboxes, etc.)
        # or if dnspython isn't installed.
        known_mx = {
            "yahoo.com":    "mta5.am0.yahoodns.net",
            "outlook.com":  "outlook-com.olc.protection.outlook.com",
            "hotmail.com":  "hotmail-com.olc.protection.outlook.com",
            "aol.com":      "mailin-01.mx.aol.com",
            "comcast.net":  "mx1.comcast.net",
            "att.net":      "al-ip4-mx-vip1.prodigy.net",
            "bellsouth.net": "gateway-f1.isp.att.net",
            "mail.com":     "mx00.mail.com",
        }

        # Try live DNS lookup first (most accurate)
        if HAS_DNS:
            try:
                answers = dns.resolver.resolve(domain, "MX")
                best = sorted(answers, key=lambda r: r.preference)[0]
                return str(best.exchange).rstrip(".")
            except Exception as e:
                logger.debug(f"MX lookup failed for {domain}: {e}")

        # Fall back to hardcoded records for common providers
        return known_mx.get(domain)

    # =========================================================================
    # HELPER METHODS (reused from skip_tracer.py - same logic)
    # =========================================================================

    @staticmethod
    def _is_business_name(name):
        """Checks if a name is likely a business rather than a person."""
        business_indicators = [
            "llc", "inc", "corp", "ltd", "l.l.c", "l.p.",
            "trust", "bank", "mortgage", "association", "assoc",
            "holdings", "properties", "investments", "capital",
            "federal", "national", "ventures", "group",
            "fannie mae", "freddie mac", "hud",
            "secretary of", "department of", "county of",
        ]
        name_lower = name.lower()
        return any(indicator in name_lower for indicator in business_indicators)

    @staticmethod
    def _parse_name(full_name):
        """Splits a full name into (first, last). Handles 'Last, First' format."""
        if not full_name:
            return ("", "")

        name = full_name.strip()
        name = re.sub(r"\b(Mr|Mrs|Ms|Dr|Jr|Sr|II|III|IV)\b\.?", "", name, flags=re.IGNORECASE)
        name = name.strip(" ,.")

        if "," in name:
            parts = [p.strip() for p in name.split(",")]
            if len(parts) >= 2:
                return (parts[1].split()[0].lower(), parts[0].lower())

        parts = name.split()

        if len(parts) == 0:
            return ("", "")
        elif len(parts) == 1:
            return (parts[0].lower(), "")
        elif len(parts) == 2:
            return (parts[0].lower(), parts[1].lower())
        else:
            return (parts[0].lower(), parts[-1].lower())


# =============================================================================
# STANDALONE TEST
# =============================================================================
if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    finder = EmailFinder()

    # Test with a sample name
    test_names = ["John Smith", "Maria Garcia", "Robert Johnson"]

    for name in test_names:
        print(f"\n{'='*50}")
        print(f"Finding email for: {name}")
        print(f"{'='*50}")

        # Show top 10 candidates
        first, last = finder._parse_name(name)
        candidates = finder._generate_candidates(first, last)

        print(f"\nTop 10 guesses (of {len(candidates)} total):")
        for i, c in enumerate(candidates[:10], 1):
            print(f"  {i:2d}. {c['email']:35s}  score={c['score']:3d}  pattern={c['pattern']}")

        # Try to verify
        email = finder.find_email(name)
        print(f"\nBest result: {email or '(none verified)'}")
