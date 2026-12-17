"""Store the Groq API key in Windows Credential Manager (same vault as pilot passwords).
Reads GROQ_API_KEY from the environment, never prints it."""
import os
import keyring
VAULT = 'spacemolt-course-test'
key = os.environ.get('GROQ_API_KEY', '').strip()
if not key.startswith('gsk_'):
    raise SystemExit('GROQ_API_KEY missing or malformed; nothing stored')
keyring.set_password(VAULT, 'GROQ_API_KEY', key)
if keyring.get_password(VAULT, 'GROQ_API_KEY') != key:
    raise SystemExit('Credential store verification failed')
print('[PASS] Groq key stored in Windows Credential Manager (not printed)')
