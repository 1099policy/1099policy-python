from __future__ import absolute_import, division, print_function

# Configuration variables

client_id = None
api_base = "https://api.1099policy.com"
# No default key. Every release up to 1.1.12 shipped a real sandbox key
# here, so anyone who installed the package and never set their own was
# authenticating as that organization. Set `ten99policy.api_key` yourself;
# a request made without one raises AuthenticationError with the hint.
api_key = None
api_version = None
# Check the API's TLS certificate. Up to 1.1.13 this defaulted to False and
# the requests client ignored it anyway, so anyone who could intercept the
# traffic could pose as the API and read the API key (Notion #518). Set it to
# False only if you really need to (for example a proxy that re-signs traffic).
verify_ssl_certs = True
proxy = None
default_http_client = None
max_network_retries = 0
environment = 'sandbox'

# Console logging: None (the default) prints nothing, 'info' prints one line
# per request and response (method, path, status), 'debug' also prints the
# request and response bodies with sensitive fields masked. Up to 1.1.13 this
# defaulted to 'debug', which put full bodies in customers' logs (Notion #519).
# The TEN99POLICY_LOG environment variable works the same way.
log = None

# API resources
from ten99policy.api_resources import *  # noqa
