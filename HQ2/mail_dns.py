"""Public DNS route test, never an SMTP mailbox probe."""
from functools import lru_cache
try:
    import dns.resolver
    import dns.exception
except ImportError:
    dns=None

@lru_cache(maxsize=2048)
def status(domain):
    if dns is None:return 'unavailable'
    try:
        resolver=dns.resolver.Resolver()
        resolver.timeout=1.5
        resolver.lifetime=3
        mx=resolver.resolve(domain,'MX')
        if any(str(x.exchange)=='.' for x in mx):return 'invalid'
        return 'mx'
    except dns.resolver.NXDOMAIN:return 'invalid'
    except dns.resolver.NoAnswer:
        # SMTP can fall back to address records when no MX is published (RFC 5321).
        for kind in ('A','AAAA'):
            try:
                if resolver.resolve(domain,kind):return 'address'
            except dns.resolver.NXDOMAIN:return 'invalid'
            except dns.resolver.NoAnswer:continue
            except dns.exception.DNSException:return 'unknown'
        return 'invalid'
    except (dns.exception.DNSException,OSError):return 'unknown'
