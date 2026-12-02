#!/usr/bin/env python

r"""
================================================================================
Zyxel Router Configuration Backup/Restore Tool
================================================================================

DESCRIPTION:
    This tool provides comprehensive functionality for working with Zyxel router
    configuration backups. It can download, decrypt, encrypt, and restore
    configuration files.

FEATURES:
    - Download encrypted backups from Zyxel routers via HTTP
    - Decrypt configuration files encrypted with AES-256-CBC
    - Encrypt configuration files for restoration
    - Restore configurations to router (triggers reboot)

ENCRYPTION DETAILS:
    - Algorithm: AES-256-CBC
    - Key Derivation: MD5 (OpenSSL EVP_BytesToKey)
    - Password: EwhJaD44DfprDOs7OXx9jzAtLg5PKtD8 (hardcoded in firmware)
    - Format: OpenSSL salted encryption (begins with "Salted__")

AUTHENTICATION:
    The router uses MD5-based authentication:
    1. Login page provides a Session ID (SID)
    2. Client calculates: MD5(password:sid)
    3. Submit hash with username
    4. Server validates and creates session cookie (COOKIE_SESSION_KEY)

FILE FORMAT:
    Encrypted:  Salted OpenSSL format (starts with "Salted__")
    Decrypted:  XML following TR-069 InternetGatewayDevice schema

ROUTER WEB INTERFACE:
    - Login Page:   /cgi-bin/login_advance.cgi
    - Backup/Restore: /cgi-bin/backupRestore.cgi
    - Backup File:  /romfile.cfg

USAGE EXAMPLES:
    # Download encrypted backup
    python zyxel_backup_restore.py download -u admin -p password -o config-current.cfg

    # Decrypt existing backup
    python zyxel_backup_restore.py decrypt -i config-current.cfg -o config-current.xml

    # Encrypt configuration
    python zyxel_backup_restore.py encrypt -i config-edited.xml -o config-edited.cfg

    # Restore configuration (WARNING: reboots router)
    python zyxel_backup_restore.py restore -i config-edited.cfg -u admin -p password

    # Use custom router IP
    python zyxel_backup_restore.py download -u admin -p password -o config-current.cfg -r 10.0.0.1

REQUIREMENTS:
    Python:
        - Python 3.14 or higher
        - Standard library only (no external packages)

    System Tools:
        - openssl: For encryption/decryption operations

INSTALLATION (System Tools):
    Windows (PowerShell):
        Install OpenSSL:
            winget install ShiningLight.OpenSSL.Light
        Add to Path:
            $oldPath = [Environment]::GetEnvironmentVariable("Path", "User")
            $newPath = $oldPath + ";C:\Program Files\OpenSSL-Win64\bin"
            [Environment]::SetEnvironmentVariable("Path", $newPath, "User")

    macOS:
        brew install openssl

    Arch Linux:
        sudo pacman -S openssl

    Ubuntu/Debian:
        sudo apt-get install openssl

    RHEL/CentOS:
        sudo yum install openssl

SECURITY NOTES:
    WARNING: This tool exposes several security vulnerabilities in the router:

    1. Hardcoded Encryption Key: Same password across all devices of same model
    2. Weak Key Derivation: MD5 is deprecated and vulnerable to attacks
    3. No Authentication: CBC mode without HMAC allows tampering attacks
    4. Plaintext Credentials: All passwords visible in decrypted config
    5. MD5 Password Hashing: Weak hashing algorithm for authentication

    RECOMMENDATIONS:
    - Only use on devices you own or have permission to access
    - Change default admin passwords immediately
    - Restrict web interface access to LAN only
    - Keep firmware updated
    - Don't share backup files publicly

LEGAL DISCLAIMER:
    This tool is provided for educational and research purposes only.
    Users should:
    - Only analyze devices they own or have explicit permission to examine
    - Comply with all applicable laws and regulations
    - Use this information responsibly and ethically
    - Respect manufacturer intellectual property

    Unauthorized access to network devices may be illegal in your jurisdiction.

TECHNICAL IMPLEMENTATION DETAILS:

    LOGIN PROCESS:
        1. GET /cgi-bin/login_advance.cgi
        2. Extract SID from JavaScript: var sid = 'XXXXXXXX'
        3. Calculate hash = MD5(password:sid)
        4. POST with Loginuser, LoginPasswordValue (hash), LoginSidValue, submitValue=1
        5. Receive COOKIE_SESSION_KEY in response
        6. Use cookie for subsequent requests

    BACKUP DOWNLOAD:
        1. POST /cgi-bin/backupRestore.cgi with configFilter=1
        2. GET /romfile.cfg after the export response completes
        3. File is encrypted with OpenSSL AES-256-CBC

    BACKUP RESTORE:
        1. Encrypt XML file first (must be encrypted!)
        2. POST /cgi-bin/backupRestore.cgi as multipart/form-data
        3. Field: tools_FW_UploadFile (file data)
        4. Field: postflag = "1"
        5. Router validates, applies, and reboots

    ENCRYPTION COMMAND (used by router):
        openssl aes-256-cbc -md MD5 -k EwhJaD44DfprDOs7OXx9jzAtLg5PKtD8 \\
            -e -in /var/config.cfg -out /var/romfile.cfg

    DECRYPTION COMMAND (used by router):
        openssl aes-256-cbc -md MD5 -k EwhJaD44DfprDOs7OXx9jzAtLg5PKtD8 \\
            -d -in /var/tmp/upload_config.cfg -out /var/tmp/decrypt_config.cfg

CONFIGURATION FILE STRUCTURE:
    <?xml version="1.0" encoding="UTF-8"?>
    <InternetGatewayDevice>
      <X_5067F0_Ext>
        <!-- Vendor-specific extensions -->
        <WebHttp>...</WebHttp>
        <WlanScheduler>...</WlanScheduler>
      </X_5067F0_Ext>
      <ManagementServer>
        <!-- TR-069 management settings -->
      </ManagementServer>
      <LANDevice>
        <!-- LAN configuration -->
      </LANDevice>
      <WANDevice>
        <!-- WAN configuration -->
      </WANDevice>
    </InternetGatewayDevice>

TROUBLESHOOTING:
    Login Fails:
        - Verify username and password are correct
        - Check router IP address is accessible
        - Ensure web interface is enabled
        - Try accessing manually via browser first

    Decryption Fails:
        - Verify file starts with "Salted__" (check with hexdump)
        - Ensure OpenSSL is installed
        - Check if firmware version uses different encryption password

    Download Returns HTML:
        - Session may have expired, try logging in again
        - Check if backup creation is supported on this firmware
        - Verify router isn't in restricted mode

    Restore Fails:
        - Ensure file is encrypted before upload
        - Verify XML structure is valid
        - Check that configuration is compatible with firmware version
        - Router may need factory reset if it becomes unresponsive

VERSION HISTORY:
    v1.0 (2024-11-18): Initial release
        - Full backup/restore functionality
        - Automated encryption/decryption

AUTHOR: Security Research Team
LICENSE: Educational and Research Use Only
================================================================================
"""

import sys
import os
import hashlib
import subprocess
import argparse
import getpass
import json
import re
import socket
import ssl
from pathlib import Path
from typing import Optional
import urllib.request
import urllib.parse
import urllib.error
import http.cookiejar

# ============================================================================
# CONFIGURATION CONSTANTS
# ============================================================================

# Encryption passwords found in firmware
# - AOT5221ZY / AOT5222ZY / PMG5617-R20B: /lib/MSTC/libCmd.so
# - AAP4221ZY (AirFiber IDU, AAP4221ZY_R_1.5): Zyxel EX3310-T0 OEM firmware
ENCRYPTION_PASSWORD = "EwhJaD44DfprDOs7OXx9jzAtLg5PKtD8"
AAP4221ZY_ENCRYPTION_PASSWORD = "eqceIcM3cBmbUnysiUw4uG4aVaPE31mh"
KNOWN_ENCRYPTION_PASSWORDS = [
    ENCRYPTION_PASSWORD,
    AAP4221ZY_ENCRYPTION_PASSWORD,
]
MODEL_ENCRYPTION_PASSWORDS = {
    "AAP4221ZY": AAP4221ZY_ENCRYPTION_PASSWORD,
}

# Default router configuration
DEFAULT_ROUTER_IP = "192.168.1.1"
DEFAULT_USERNAME = "admin"


def extract_router_host(router_ip: str) -> str:
    """Return bare hostname/IP from a bare address or HTTP/HTTPS URL."""
    target = router_ip if '://' in router_ip else f"http://{router_ip}"
    parsed = urllib.parse.urlsplit(target.rstrip('/'))
    if not parsed.hostname:
        raise ValueError("Router must be an IP address or HTTP/HTTPS URL without a path")
    if ':' in parsed.hostname:
        return f"[{parsed.hostname}]"
    return parsed.hostname

def get_router_credentials(require_password=True):
    """Read .env and prompt for any missing router details"""
    env_file = Path(__file__).resolve().with_name(".env")
    values = {}
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            key, value = line.split("=", 1)
            value = value.strip()
            if value.startswith('"'):
                value = json.loads(value)
            elif value.startswith("'") and value.endswith("'"):
                value = value[1:-1]
            values[key.strip()] = value

    changed = False
    for key, label, default in [
        ("ROUTER_IP", "Router IP", DEFAULT_ROUTER_IP),
        ("USERNAME", "Username", DEFAULT_USERNAME),
    ]:
        if not values.get(key):
            values[key] = input(f"{label} [{default}]: ").strip() or default
            changed = True
    if require_password and not values.get("PASSWORD"):
        values["PASSWORD"] = getpass.getpass("Router password: ", echo_char="*")
        if not values["PASSWORD"]:
            raise SystemExit("Password is required")
        changed = True

    if changed:
        with env_file.open("w", encoding="utf-8") as output:
            env_file.chmod(0o600)
            for key, value in values.items():
                output.write(f"{key}={json.dumps(value, ensure_ascii=False)}\n")
        print(f"Router details saved in {env_file}")
    return values["ROUTER_IP"], values["USERNAME"], values.get("PASSWORD")


# ANSI color codes for terminal output
class Colors:
    """ANSI color codes for colored terminal output"""
    RED = '\033[0;31m'
    GREEN = '\033[0;32m'
    YELLOW = '\033[1;33m'
    BLUE = '\033[0;34m'
    NC = '\033[0m'  # No Color


# ============================================================================
# LOGGER CLASS
# ============================================================================

class Logger:
    """
    Simple logger with colored output for different message types

    Methods:
        info(msg):    Blue info messages
        success(msg): Green success messages
        warning(msg): Yellow warning messages
        error(msg):   Red error messages
        header(msg):  Green section headers
    """

    @staticmethod
    def info(msg: str):
        """Print informational message in blue"""
        print(f"{Colors.BLUE}[INFO]{Colors.NC} {msg}")

    @staticmethod
    def success(msg: str):
        """Print success message in green"""
        print(f"{Colors.GREEN}[SUCCESS]{Colors.NC} {msg}")

    @staticmethod
    def warning(msg: str):
        """Print warning message in yellow"""
        print(f"{Colors.YELLOW}[WARNING]{Colors.NC} {msg}")

    @staticmethod
    def error(msg: str):
        """Print error message in red to stderr"""
        print(f"{Colors.RED}[ERROR]{Colors.NC} {msg}", file=sys.stderr)

    @staticmethod
    def header(msg: str):
        """Print section header in green"""
        print(f"\n{Colors.GREEN}{'=' * 50}{Colors.NC}")
        print(f"{Colors.GREEN}{msg}{Colors.NC}")
        print(f"{Colors.GREEN}{'=' * 50}{Colors.NC}")


# ============================================================================
# MAIN TOOL CLASS
# ============================================================================

class ZyxelBackupTool:
    """
    Main class for Zyxel router backup/restore operations

    This class handles all interactions with the Zyxel router including:
    - Authentication and session management
    - Downloading encrypted backups
    - Encrypting and decrypting configuration files
    - Restoring configurations

    Attributes:
        base_url (str): Router URL, using HTTP for bare addresses
        cookie_jar (CookieJar): HTTP cookie storage
        opener (OpenerDirector): URL opener with cookie handling

    Example:
        tool = ZyxelBackupTool(router_ip="192.168.1.1")
        if tool.login("admin", "password"):
            tool.download_backup("config-current.cfg")
            tool.decrypt_backup("config-current.cfg", "config-current.xml")
    """

    def __init__(self, router_ip: str = DEFAULT_ROUTER_IP):
        """
        Initialize the Zyxel Backup Tool

        Args:
            router_ip: IP address or HTTP/HTTPS URL (bare addresses auto-detect HTTP/HTTPS)
        """
        self._explicit_scheme = '://' in router_ip
        self._scheme_resolved = self._explicit_scheme
        self.base_url = (
            router_ip if self._explicit_scheme else f"http://{router_ip}"
        ).rstrip('/')
        parsed_url = urllib.parse.urlsplit(self.base_url)
        if (parsed_url.scheme not in ('http', 'https') or not parsed_url.hostname
                or parsed_url.username is not None or parsed_url.password is not None
                or parsed_url.path or parsed_url.query or parsed_url.fragment):
            raise ValueError("Router must be an IP address or HTTP/HTTPS URL without a path")

        self.cookie_jar = http.cookiejar.CookieJar()
        self.encryption_password = ENCRYPTION_PASSWORD
        # Support HTTPS with self-signed certificates (common on routers)
        ssl_context = ssl.create_default_context()
        ssl_context.check_hostname = False
        ssl_context.verify_mode = ssl.CERT_NONE
        https_handler = urllib.request.HTTPSHandler(context=ssl_context)
        self.opener = urllib.request.build_opener(
            https_handler,
            urllib.request.HTTPCookieProcessor(self.cookie_jar)
        )

    @staticmethod
    def _is_port_open(host: str, port: int, timeout: float = 1.5) -> bool:
        """Check whether TCP port is accepting connections."""
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return True
        except OSError:
            return False

    def _resolve_scheme(self):
        """Auto-detect HTTP vs HTTPS when initialized with a bare IP/hostname."""
        if self._scheme_resolved:
            return
        parsed = urllib.parse.urlsplit(self.base_url)
        host = parsed.hostname
        if not host:
            self._scheme_resolved = True
            return
        if parsed.port is not None:
            self._scheme_resolved = True
            return
        if not self._is_port_open(host, 80) and self._is_port_open(host, 443):
            self.base_url = f"https://{parsed.netloc}"
        self._scheme_resolved = True

    def _detect_model_encryption_key(self):
        """Best-effort detection of router model to select matching encryption key."""
        try:
            home_html = self._make_request(f"{self.base_url}/").decode('utf-8', errors='ignore')
            match = re.search(r'<div[^>]+class=["\']model-name["\'][^>]*>([^<]+)</div>', home_html)
            if match:
                model = match.group(1).strip()
                if model in MODEL_ENCRYPTION_PASSWORDS:
                    self.encryption_password = MODEL_ENCRYPTION_PASSWORDS[model]
        except Exception:
            pass

    def _calculate_md5(self, data: str) -> str:
        """
        Calculate MD5 hash of string

        Used for password authentication: hash = MD5(password:sid)

        Args:
            data: String to hash

        Returns:
            MD5 hash as hexadecimal string
        """
        return hashlib.md5(data.encode('latin-1')).hexdigest()

    def _make_request(self, url: str, data: Optional[dict] = None,
                     headers: Optional[dict] = None) -> bytes:
        """
        Make HTTP request with cookie handling

        Args:
            url: URL to request
            data: Optional POST data dictionary
            headers: Optional HTTP headers dictionary

        Returns:
            Response body as bytes

        Raises:
            urllib.error.URLError: If request fails
        """
        if headers is None:
            headers = {}

        if data:
            data = urllib.parse.urlencode(data).encode()

        request = urllib.request.Request(url, data=data, headers=headers)
        response = self.opener.open(request)
        return response.read()

    def login(self, username: str, password: str) -> bool:
        """
        Login to router and establish session

        Authentication process:
        1. GET login page to obtain Session ID (SID)
        2. Calculate MD5 hash: hash = MD5(password:sid)
        3. POST with username, hash, SID, and submit flag
        4. Verify COOKIE_SESSION_KEY is set in response

        Args:
            username: Router admin username (usually "admin")
            password: Router admin password

        Returns:
            True if login successful, False otherwise

        Example:
            tool = ZyxelBackupTool()
            if tool.login("admin", "mypassword"):
                print("Login successful!")
        """
        self._resolve_scheme()
        Logger.header("Logging into Router")
        Logger.info(f"Router: {self.base_url}")
        Logger.info(f"Username: {username}")

        try:
            # Get login page and extract SID
            Logger.info("Fetching login page...")
            login_url = f"{self.base_url}/cgi-bin/login_advance.cgi"
            try:
                login_page = self._make_request(login_url).decode('utf-8', errors='ignore')
            except (urllib.error.URLError, OSError):
                if not self._explicit_scheme and self.base_url.startswith("http://"):
                    self.base_url = "https://" + self.base_url[len("http://"):]
                    Logger.info(f"Retrying over HTTPS: {self.base_url}")
                    login_url = f"{self.base_url}/cgi-bin/login_advance.cgi"
                    login_page = self._make_request(login_url).decode('utf-8', errors='ignore')
                else:
                    raise

            # Extract SID from JavaScript: var sid = 'XXXXXXXX'
            sid_match = re.search(r"var sid = '([^']+)'", login_page)
            if not sid_match:
                Logger.error("Failed to extract SID from login page")
                return False

            sid = sid_match.group(1)

            # Calculate MD5 hash: MD5(password:sid)
            # encodeURIComponent equivalent + lowercase hex escapes
            temp_encode_pwd_val = urllib.parse.quote(password, safe="!'()*")
            temp_encode_pwd_val = re.sub(
                r'%[0-9A-F]{2}',
                lambda m: m.group(0).lower(),
                temp_encode_pwd_val
            )
            password = temp_encode_pwd_val
            hash_input = f"{password}:{sid}"

            password_hash = self._calculate_md5(hash_input)

            # Perform login
            Logger.info("Authenticating...")
            login_data = {
                "Loginuser": username,
                "LoginPasswordValue": password_hash,
                "LoginSidValue": sid,
                "submitValue": "1",
            }
            self._make_request(login_url, data=login_data)

            # Verify login by checking for session cookie
            session_cookie = None
            for cookie in self.cookie_jar:
                if cookie.name == "COOKIE_SESSION_KEY":
                    session_cookie = cookie.value
                    break

            if session_cookie:
                self._detect_model_encryption_key()
                Logger.success("Login successful!")
                return True
            else:
                Logger.error("Login failed!")
                return False

        except Exception as e:
            Logger.error(f"Login error: {e}")
            return False

    def download_backup(self, output_file: str) -> bool:
        """
        Download encrypted backup from router

        Process:
        1. POST to /cgi-bin/backupRestore.cgi with configFilter=1
        2. GET /romfile.cfg after the export response completes
        3. Verify file starts with "Salted__" header

        Args:
            output_file: Path to save encrypted backup file

        Returns:
            True if download successful, False otherwise

        Note:
            Requires active session (call login() first)

        Example:
            tool.login("admin", "password")
            tool.download_backup("config-current.cfg")
        """
        Logger.header("Downloading Backup from Router")

        try:
            # Trigger backup creation
            Logger.info("Triggering backup creation...")
            backup_url = f"{self.base_url}/cgi-bin/backupRestore.cgi"
            headers = {"Referer": backup_url}
            self._make_request(backup_url, data={"configFilter": "1"}, headers=headers)

            # Download backup
            Logger.info("Downloading backup file...")
            romfile_url = f"{self.base_url}/romfile.cfg"
            backup_data = self._make_request(romfile_url, headers=headers)

            # Save to file
            with open(output_file, 'wb') as f:
                f.write(backup_data)

            # Verify download
            if os.path.exists(output_file) and os.path.getsize(output_file) > 0:
                # Check if it's actually encrypted (should start with "Salted__")
                with open(output_file, 'rb') as f:
                    header = f.read(8)
                    if header == b'Salted__':
                        size = os.path.getsize(output_file)
                        Logger.success(f"Backup downloaded successfully: {output_file} ({size} bytes)")
                        return True
                    else:
                        Logger.error("Downloaded file is not encrypted (may be an error page)")
                        with open(output_file, 'r') as f:
                            print(f.read())
                        return False
            else:
                Logger.error("Download failed!")
                return False

        except Exception as e:
            Logger.error(f"Download error: {e}")
            return False

    def decrypt_backup(self, input_file: str, output_file: str,
                      password: Optional[str] = None) -> bool:
        """
        Decrypt backup file using OpenSSL AES-256-CBC

        Decryption command equivalent:
            openssl aes-256-cbc -md MD5 -k <password> -d -in <input> -out <output>

        File format:
            Bytes 0-7:   "Salted__" (ASCII header)
            Bytes 8-15:  8-byte random salt
            Bytes 16+:   AES-256-CBC encrypted data

        Args:
            input_file: Path to encrypted backup file
            output_file: Path to save decrypted XML file
            password: Encryption password (default: auto-detect from known firmware keys)

        Returns:
            True if decryption successful, False otherwise

        Example:
            tool.decrypt_backup("config-current.cfg", "config-current.xml")
        """
        Logger.header("Decrypting Backup File")
        Logger.info(f"Input: {input_file}")
        Logger.info(f"Output: {output_file}")

        # Verify input file exists
        if not os.path.exists(input_file):
            Logger.error(f"Input file not found: {input_file}")
            return False

        # Check if file is encrypted
        with open(input_file, 'rb') as f:
            header = f.read(8)
            if header != b'Salted__':
                Logger.warning("File does not appear to be OpenSSL encrypted (no 'Salted__' header)")

        candidates = [password] if password is not None else KNOWN_ENCRYPTION_PASSWORDS

        try:
            # Decrypt using OpenSSL
            Logger.info("Decrypting...")
            for idx, candidate_pw in enumerate(candidates):
                cmd = [
                    'openssl', 'aes-256-cbc',
                    '-md', 'MD5',
                    '-k', candidate_pw,
                    '-d',
                    '-in', input_file,
                    '-out', output_file
                ]

                result = subprocess.run(cmd, capture_output=True, text=True)

                # Verify output is valid XML (only accept clean decrypts)
                if result.returncode == 0 and os.path.exists(output_file) and os.path.getsize(output_file) > 0:
                    with open(output_file, 'r', errors='ignore') as f:
                        first_line = f.readline().strip()
                        if first_line.startswith('<?xml'):
                            size = os.path.getsize(output_file)
                            with open(output_file, 'r', errors='ignore') as f:
                                lines = len(f.readlines())
                            self.encryption_password = candidate_pw
                            Logger.success("Decryption successful!")
                            Logger.info(f"Output file: {output_file} ({size} bytes, {lines} lines)")
                            return True

                if os.path.exists(output_file):
                    os.remove(output_file)

                if idx < len(candidates) - 1:
                    continue
                if result.returncode != 0 and 'bad decrypt' in result.stderr:
                    Logger.error("Decryption failed! Wrong password or corrupted file.")
                else:
                    Logger.error("Decrypted file is not XML (decryption may have failed)")
                return False

            Logger.error("Decryption failed!")
            return False

        except FileNotFoundError:
            Logger.error("OpenSSL not found! Please install OpenSSL.")
            return False
        except Exception as e:
            Logger.error(f"Decryption error: {e}")
            return False

    def encrypt_config(self, input_file: str, output_file: str,
                      password: Optional[str] = None) -> bool:
        """
        Encrypt configuration file using OpenSSL AES-256-CBC

        Encryption command equivalent:
            openssl aes-256-cbc -md MD5 -k <password> -e -in <input> -out <output>

        Output format:
            Bytes 0-7:   "Salted__" (ASCII header)
            Bytes 8-15:  8-byte random salt
            Bytes 16+:   AES-256-CBC encrypted data

        Args:
            input_file: Path to XML configuration file
            output_file: Path to save encrypted backup file
            password: Encryption password (default: key detected during decryption or ENCRYPTION_PASSWORD)

        Returns:
            True if encryption successful, False otherwise

        Note:
            Input file should be valid XML in TR-069 format

        Example:
            tool.encrypt_config("config-edited.xml", "config-edited.cfg")
        """
        if password is None:
            password = self.encryption_password
        Logger.header("Encrypting Configuration File")
        Logger.info(f"Input: {input_file}")
        Logger.info(f"Output: {output_file}")

        # Verify input file exists
        if not os.path.exists(input_file):
            Logger.error(f"Input file not found: {input_file}")
            return False

        # Check if file is XML
        with open(input_file, 'r') as f:
            first_line = f.readline().strip()
            if not first_line.startswith('<?xml'):
                Logger.warning("Input file does not appear to be XML")

        try:
            # Encrypt using OpenSSL
            Logger.info("Encrypting...")
            cmd = [
                'openssl', 'aes-256-cbc',
                '-md', 'MD5',
                '-k', password,
                '-e',
                '-in', input_file,
                '-out', output_file
            ]

            result = subprocess.run(cmd, capture_output=True, text=True)

            if result.returncode != 0:
                Logger.error(f"Encryption failed: {result.stderr}")
                return False

            # Verify output has correct format
            if os.path.exists(output_file) and os.path.getsize(output_file) > 0:
                with open(output_file, 'rb') as f:
                    header = f.read(8)
                    if header == b'Salted__':
                        size = os.path.getsize(output_file)
                        Logger.success("Encryption successful!")
                        Logger.info(f"Output file: {output_file} ({size} bytes)")
                        return True
                    else:
                        Logger.error("Encrypted file format is incorrect")
                        return False
            else:
                Logger.error("Encryption failed!")
                return False

        except FileNotFoundError:
            Logger.error("OpenSSL not found! Please install OpenSSL.")
            return False
        except Exception as e:
            Logger.error(f"Encryption error: {e}")
            return False

    def restore_backup(self, config_file: str) -> bool:
        """
        Upload and restore configuration to router

        WARNING: This will reboot the router!

        Process:
        1. Verify file is encrypted (must start with "Salted__")
        2. Create multipart/form-data request
        3. POST to /cgi-bin/backupRestore.cgi with:
           - tools_FW_UploadFile: encrypted file data
           - postflag: "1"
        4. Router applies configuration and reboots

        Form structure from router JavaScript:
            <form name="uiPostUpdateForm" method="post"
                  action="/cgi-bin/backupRestore.cgi"
                  enctype="multipart/form-data">
              <input type="file" name="tools_FW_UploadFile" />
              <input type="hidden" name="postflag" value="1" />
            </form>

        Args:
            config_file: Path to encrypted configuration file

        Returns:
            True if upload successful, False otherwise

        Note:
            - Configuration file MUST be encrypted first
            - Router will reboot after successful restore
            - Will need to login again after reboot

        Example:
            tool.encrypt_config("config-edited.xml", "config-edited.cfg")
            tool.login("admin", "password")
            tool.restore_backup("config-edited.cfg")
        """
        Logger.header("Restoring Configuration to Router")
        Logger.warning("This will overwrite router configuration and reboot the device!")

        # Verify file is encrypted
        with open(config_file, 'rb') as f:
            header = f.read(8)
            if header != b'Salted__':
                Logger.error("Configuration file must be encrypted first!")
                Logger.info(f"Use: {sys.argv[0]} encrypt -i <xml_file> -o <encrypted_file>")
                return False

        try:
            Logger.info("Uploading configuration...")
            backup_url = f"{self.base_url}/cgi-bin/backupRestore.cgi"

            # Read file data
            with open(config_file, 'rb') as f:
                file_data = f.read()

            # Create multipart form data
            # This mimics the HTML form submission from the web interface
            boundary = '----WebKitFormBoundary' + os.urandom(16).hex()
            headers = {
                'Content-Type': f'multipart/form-data; boundary={boundary}',
                'Referer': backup_url
            }

            # Build multipart body
            # Format follows RFC 2388 (multipart/form-data)
            body = []
            body.append(f'--{boundary}'.encode())
            body.append(b'Content-Disposition: form-data; name="tools_FW_UploadFile"; filename="config.cfg"')
            body.append(b'Content-Type: application/octet-stream')
            body.append(b'')
            body.append(file_data)
            for field_name, field_val in [
                (b"restoreFlag", b"2"),
                (b"postflag", b"1"),
                (b"HTML_HEADER_TYPE", b"1"),
                (b"act", b"1"),
            ]:
                body.append(f'--{boundary}'.encode())
                body.append(b'Content-Disposition: form-data; name="' + field_name + b'"')
                body.append(b'')
                body.append(field_val)
            body.append(f'--{boundary}--'.encode())
            body.append(b'')

            body_bytes = b'\r\n'.join(body)

            # Make request
            request = urllib.request.Request(
                backup_url,
                data=body_bytes,
                headers=headers
            )
            self.opener.open(request)

            Logger.success("Configuration uploaded!")
            Logger.warning("Router is rebooting... This may take 1-2 minutes.")
            Logger.info("You will need to log in again after reboot.")
            return True

        except Exception as e:
            Logger.error(f"Restore error: {e}")
            return False


# ============================================================================
# COMMAND LINE INTERFACE
# ============================================================================

def main():
    """
    Main entry point for command-line interface

    Parses command-line arguments and executes the requested operation.
    """
    parser = argparse.ArgumentParser(
        description='Zyxel Router Backup/Restore Tool v1.0',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
EXAMPLES:
  Download encrypted backup:
    %(prog)s download -u admin -p password -o config-current.cfg

  Restore encrypted configuration (reboots router):
    %(prog)s restore -i config-edited.cfg -u admin -p password

  Decrypt existing backup file:
    %(prog)s decrypt -i config-current.cfg -o config-current.xml

  Encrypt configuration file:
    %(prog)s encrypt -i config-edited.xml -o config-edited.cfg

  Use custom router IP:
    %(prog)s download -u admin -p password -o config-current.cfg -r 10.0.0.1

COMMANDS:
  download     Download encrypted backup from router
  decrypt      Decrypt an encrypted backup file
  encrypt      Encrypt a configuration file
  restore      Restore configuration to router (reboots!)

For detailed documentation, see the header comments in this script.
        """
    )

    parser.add_argument('command', choices=['download', 'decrypt', 'encrypt', 'restore'], help='Command to execute')

    parser.add_argument('-r', '--router', default=DEFAULT_ROUTER_IP,
                       help=f'Router IP or HTTP/HTTPS URL (default: {DEFAULT_ROUTER_IP})')
    parser.add_argument('-u', '--username', default=DEFAULT_USERNAME,
                       help=f'Router username (default: {DEFAULT_USERNAME})')
    parser.add_argument('-p', '--password', help='Router password')
    parser.add_argument('-i', '--input', help='Input file path')
    parser.add_argument('-o', '--output', help='Output file path')
    parser.add_argument('-k', '--key', default=None,
                       help='Encryption password (default: auto-detect for decrypt, firmware default for encrypt)')

    args = parser.parse_args()

    # Create tool instance
    tool = ZyxelBackupTool(router_ip=args.router)

    # Execute command
    if args.command == 'download':
        if not args.password or not args.output:
            Logger.error("download requires --password and --output")
            sys.exit(1)
        if tool.login(args.username, args.password):
            success = tool.download_backup(args.output)
            sys.exit(0 if success else 1)
        sys.exit(1)

    elif args.command == 'decrypt':
        if not args.input or not args.output:
            Logger.error("decrypt requires --input and --output")
            sys.exit(1)
        success = tool.decrypt_backup(args.input, args.output, args.key)
        sys.exit(0 if success else 1)

    elif args.command == 'encrypt':
        if not args.input or not args.output:
            Logger.error("encrypt requires --input and --output")
            sys.exit(1)
        success = tool.encrypt_config(args.input, args.output, args.key)
        sys.exit(0 if success else 1)

    elif args.command == 'restore':
        if not args.password or not args.input:
            Logger.error("restore requires --password and --input")
            sys.exit(1)
        confirm = input("Are you sure you want to restore configuration? This will reboot the router (yes/no): ")
        if confirm.lower() != 'yes':
            Logger.info("Restore cancelled")
            sys.exit(0)
        if tool.login(args.username, args.password):
            success = tool.restore_backup(args.input)
            sys.exit(0 if success else 1)
        sys.exit(1)


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        Logger.warning("\nOperation cancelled by user")
        sys.exit(130)
    except Exception as e:
        Logger.error(f"Unexpected error: {e}")
        sys.exit(1)
