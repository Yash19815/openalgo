"""
Email Utility Functions for OpenAlgo

This module provides email sending functionality for SMTP configuration testing
and password reset notifications.
"""

import os
import smtplib
import ssl
from datetime import datetime
from email import encoders
from email.mime.base import MIMEBase
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import certifi

from database.settings_db import get_smtp_settings
from utils import runtime
from utils.logging import get_logger

logger = get_logger(__name__)

#: Seconds an SMTP connection may wait on the mail server under the gthread
#: worker. Password reset and the test email run on a request thread, and with
#: no timeout (the socket default) a mail server that accepts the connection
#: and never answers held that thread, one of a fixed pool, for good. Under
#: eventlet and on the development server the default is kept, as before.
SMTP_TIMEOUT_SECONDS = 20.0

#: What a send that timed out under that bound is told.
MAIL_SERVER_UNREACHABLE_MESSAGE = (
    "Could not reach the mail server. Check the SMTP host and port in settings."
)

#: What a connection refused for a certificate that does not check out is told.
#: An SMTP host entered as an IP address is the cause an operator can check for
#: themselves, because a certificate names the server, never its address.
CERTIFICATE_UNVERIFIED_MESSAGE = (
    "The mail server's security certificate could not be verified, so OpenAlgo did "
    "not connect. Enter the SMTP host by its name, for example smtp.gmail.com, not "
    "by an IP address. If it is your own mail server, it needs a certificate from a "
    "recognised authority."
)

#: What Google Workspace's SMTP relay refusing a message is told. The relay
#: accepts mail only from addresses allowed in the Admin console, and the one it
#: sees is this OpenAlgo server's own public address, different on every
#: install, so the message names the server rather than a fixed IP.
GMAIL_RELAY_DENIED_MESSAGE = (
    "Google refused to relay this email. In the Google Admin console, open the "
    "SMTP relay settings for Gmail and allow the public IP address of your "
    "OpenAlgo server. Or use smtp.gmail.com on port 587 with an app password "
    "instead."
)


def mail_tls_context() -> ssl.SSLContext:
    """A TLS context that verifies the mail server's certificate and host name.

    The SMTP login and every email, password reset links included, travel over
    this connection. Verification was once switched off here, which let anyone
    on the network path between this server and the mail server present a
    certificate of their own and read the password and the reset link. It
    stays on: a certificate that does not check out ends the connection before
    anything is sent.

    The operating system's trusted roots are loaded, and certifi's on top, so a
    host with no usable store of its own (a slim container, some Python builds)
    still verifies the public mail providers.
    """
    context = ssl.create_default_context()
    try:
        context.load_verify_locations(cafile=certifi.where())
    except OSError:
        logger.debug("certifi bundle unavailable; using the system store", exc_info=True)
    return context


def _smtp_timeout_kwargs() -> dict:
    """The ``timeout`` for an SMTP constructor: bounded only under gthread."""
    return {"timeout": SMTP_TIMEOUT_SECONDS} if runtime.gthread_active() else {}


def _timed_out(exc: BaseException) -> bool:
    """True for a send that ran into the gthread SMTP bound."""
    return isinstance(exc, TimeoutError) and runtime.gthread_active()


def _close_quietly(server) -> None:
    """Close an SMTP connection on the way out, whatever state it is in.

    ``quit()`` closes it on success; on a failure nothing did, and the socket
    stayed open until garbage collection in a worker that never restarts.
    """
    if server is None:
        return
    try:
        server.close()
    except Exception:
        logger.debug("Closing the SMTP connection failed", exc_info=True)


class EmailSendError(Exception):
    """Custom exception for email sending errors"""

    pass


def send_test_email(recipient_email, sender_name="OpenAlgo Admin"):
    """
    Send a test email to verify SMTP configuration.

    Args:
        recipient_email (str): Email address to send test email to
        sender_name (str): Name of the sender

    Returns:
        dict: Result dictionary with success status and message
    """
    try:
        smtp_settings = get_smtp_settings()
        if not smtp_settings:
            return {
                "success": False,
                "message": "SMTP settings not configured. Please configure SMTP settings first.",
            }

        # Validate required settings
        required_fields = [
            "smtp_server",
            "smtp_port",
            "smtp_username",
            "smtp_password",
            "smtp_from_email",
        ]
        missing_fields = [field for field in required_fields if not smtp_settings.get(field)]

        if missing_fields:
            return {
                "success": False,
                "message": f"Missing required SMTP settings: {', '.join(missing_fields)}",
            }

        # Create test email content
        subject = "OpenAlgo - SMTP Test Successful"

        # Create modern minimalistic HTML email
        html_content = f"""
<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>SMTP Test</title>
</head>
<body style="margin: 0; padding: 0; background-color: #0a0a0a; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif;">
    <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="min-height: 100vh;">
        <tr>
            <td align="center" style="padding: 40px 20px;">
                <table role="presentation" width="100%" style="max-width: 480px; background-color: #141414; border-radius: 16px; overflow: hidden; border: 1px solid #262626;">
                    <!-- Header -->
                    <tr>
                        <td style="padding: 40px 40px 30px 40px; text-align: center;">
                            <div style="width: 56px; height: 56px; background: linear-gradient(135deg, #22c55e 0%, #16a34a 100%); border-radius: 14px; margin: 0 auto 24px auto;">
                                <table role="presentation" width="100%" height="100%">
                                    <tr>
                                        <td align="center" valign="middle" style="font-size: 28px; color: #1a1a1a;">&#10003;</td>
                                    </tr>
                                </table>
                            </div>
                            <h1 style="margin: 0; font-size: 24px; font-weight: 600; color: #fafafa; letter-spacing: -0.5px;">Connection Verified</h1>
                            <p style="margin: 12px 0 0 0; font-size: 15px; color: #a1a1aa;">Your SMTP configuration is working</p>
                        </td>
                    </tr>

                    <!-- Details Card -->
                    <tr>
                        <td style="padding: 0 40px 30px 40px;">
                            <table role="presentation" width="100%" style="background-color: #1c1c1c; border-radius: 12px; border: 1px solid #262626;">
                                <tr>
                                    <td style="padding: 20px;">
                                        <table role="presentation" width="100%">
                                            <tr>
                                                <td style="padding: 8px 0; border-bottom: 1px solid #262626;">
                                                    <span style="font-size: 13px; color: #71717a;">Server</span><br>
                                                    <span style="font-size: 14px; color: #e4e4e7; font-weight: 500;">{smtp_settings["smtp_server"]}:{smtp_settings["smtp_port"]}</span>
                                                </td>
                                            </tr>
                                            <tr>
                                                <td style="padding: 8px 0; border-bottom: 1px solid #262626;">
                                                    <span style="font-size: 13px; color: #71717a;">Security</span><br>
                                                    <span style="font-size: 14px; color: #22c55e; font-weight: 500;">{"TLS/SSL Enabled" if smtp_settings.get("smtp_use_tls") else "No Encryption"}</span>
                                                </td>
                                            </tr>
                                            <tr>
                                                <td style="padding: 8px 0;">
                                                    <span style="font-size: 13px; color: #71717a;">Sent to</span><br>
                                                    <span style="font-size: 14px; color: #e4e4e7; font-weight: 500;">{recipient_email}</span>
                                                </td>
                                            </tr>
                                        </table>
                                    </td>
                                </tr>
                            </table>
                        </td>
                    </tr>

                    <!-- Footer -->
                    <tr>
                        <td style="padding: 0 40px 40px 40px; text-align: center;">
                            <p style="margin: 0; font-size: 13px; color: #52525b;">
                                {datetime.now().strftime("%B %d, %Y at %H:%M UTC")}
                            </p>
                            <p style="margin: 16px 0 0 0; font-size: 12px; color: #3f3f46;">
                                Sent by <span style="color: #a1a1aa;">OpenAlgo</span>
                            </p>
                        </td>
                    </tr>
                </table>
            </td>
        </tr>
    </table>
</body>
</html>
        """

        # Create plain text version
        text_content = f"""
SMTP Configuration Test - Success

Your OpenAlgo SMTP configuration is working correctly.

Server: {smtp_settings["smtp_server"]}:{smtp_settings["smtp_port"]}
Security: {"TLS/SSL Enabled" if smtp_settings.get("smtp_use_tls") else "No Encryption"}
Sent to: {recipient_email}

Date: {datetime.now().strftime("%B %d, %Y at %H:%M UTC")}

--
Sent by OpenAlgo
        """

        # Send the email
        result = send_email(
            recipient_email=recipient_email,
            subject=subject,
            text_content=text_content,
            html_content=html_content,
            smtp_settings=smtp_settings,
        )

        if result["success"]:
            logger.info(f"Test email sent successfully to {recipient_email}")
            return {
                "success": True,
                "message": f"Test email sent successfully to {recipient_email}. Please check your inbox (and spam folder).",
            }
        else:
            return result

    except Exception as e:
        error_msg = f"Failed to send test email: {str(e)}"
        logger.exception(error_msg)
        return {"success": False, "message": error_msg}


def send_password_reset_email(recipient_email, reset_link, user_name="User"):
    """
    Send password reset email.

    Args:
        recipient_email (str): Email address to send reset email to
        reset_link (str): Password reset link
        user_name (str): Name of the user

    Returns:
        dict: Result dictionary with success status and message
    """
    try:
        smtp_settings = get_smtp_settings()
        if not smtp_settings:
            return {"success": False, "message": "SMTP not configured"}

        subject = "Reset your OpenAlgo password"

        html_content = f"""
<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Password Reset</title>
</head>
<body style="margin: 0; padding: 0; background-color: #0a0a0a; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif;">
    <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="min-height: 100vh;">
        <tr>
            <td align="center" style="padding: 40px 20px;">
                <table role="presentation" width="100%" style="max-width: 480px; background-color: #141414; border-radius: 16px; overflow: hidden; border: 1px solid #262626;">
                    <!-- Header -->
                    <tr>
                        <td style="padding: 40px 40px 24px 40px; text-align: center;">
                            <div style="width: 56px; height: 56px; background: linear-gradient(135deg, #3b82f6 0%, #1d4ed8 100%); border-radius: 14px; margin: 0 auto 24px auto;">
                                <table role="presentation" width="100%" height="100%">
                                    <tr>
                                        <td align="center" valign="middle" style="font-size: 24px; color: #ffffff;">&#128274;</td>
                                    </tr>
                                </table>
                            </div>
                            <h1 style="margin: 0; font-size: 24px; font-weight: 600; color: #fafafa; letter-spacing: -0.5px;">Reset your password</h1>
                            <p style="margin: 12px 0 0 0; font-size: 15px; color: #a1a1aa; line-height: 1.5;">Hi {user_name}, we received a request to reset your password.</p>
                        </td>
                    </tr>

                    <!-- Button -->
                    <tr>
                        <td style="padding: 8px 40px 32px 40px; text-align: center;">
                            <a href="{reset_link}" style="display: inline-block; background: linear-gradient(135deg, #3b82f6 0%, #2563eb 100%); color: #ffffff; padding: 14px 32px; text-decoration: none; border-radius: 10px; font-size: 15px; font-weight: 600; letter-spacing: 0.3px;">Reset Password</a>
                        </td>
                    </tr>

                    <!-- Divider -->
                    <tr>
                        <td style="padding: 0 40px;">
                            <div style="height: 1px; background-color: #262626;"></div>
                        </td>
                    </tr>

                    <!-- Security Notice -->
                    <tr>
                        <td style="padding: 24px 40px;">
                            <table role="presentation" width="100%">
                                <tr>
                                    <td style="padding-bottom: 12px;">
                                        <span style="font-size: 13px; color: #71717a; display: flex; align-items: center;">
                                            <span style="margin-right: 8px;">&#9201;</span> Link expires in 1 hour
                                        </span>
                                    </td>
                                </tr>
                                <tr>
                                    <td>
                                        <span style="font-size: 13px; color: #71717a; display: flex; align-items: center;">
                                            <span style="margin-right: 8px;">&#128274;</span> Never share this link
                                        </span>
                                    </td>
                                </tr>
                            </table>
                        </td>
                    </tr>

                    <!-- Link fallback -->
                    <tr>
                        <td style="padding: 0 40px 24px 40px;">
                            <p style="margin: 0 0 8px 0; font-size: 12px; color: #52525b;">If the button doesn't work, copy this link:</p>
                            <p style="margin: 0; font-size: 12px; color: #3b82f6; word-break: break-all; background-color: #1c1c1c; padding: 12px; border-radius: 8px; border: 1px solid #262626;">{reset_link}</p>
                        </td>
                    </tr>

                    <!-- Footer -->
                    <tr>
                        <td style="padding: 16px 40px 32px 40px; text-align: center;">
                            <p style="margin: 0; font-size: 12px; color: #3f3f46;">
                                Didn't request this? You can safely ignore this email.
                            </p>
                            <p style="margin: 16px 0 0 0; font-size: 12px; color: #3f3f46;">
                                Sent by <span style="color: #a1a1aa;">OpenAlgo</span>
                            </p>
                        </td>
                    </tr>
                </table>
            </td>
        </tr>
    </table>
</body>
</html>
        """

        text_content = f"""
Reset your password

Hi {user_name},

We received a request to reset your OpenAlgo password. Click the link below to set a new password:

{reset_link}

This link expires in 1 hour. Never share this link with anyone.

If you didn't request this, you can safely ignore this email.

--
Sent by OpenAlgo
        """

        return send_email(
            recipient_email=recipient_email,
            subject=subject,
            text_content=text_content,
            html_content=html_content,
            smtp_settings=smtp_settings,
        )

    except Exception as e:
        error_msg = f"Failed to send password reset email: {str(e)}"
        logger.exception(error_msg)
        return {"success": False, "message": error_msg}


#: Gmail's limit on attachments, applied to their base64-encoded size, which is
#: what the mail server measures.
MAX_ATTACHMENT_BYTES = 25 * 1024 * 1024


class AttachmentTooLarge(ValueError):
    """The encoded attachments exceed MAX_ATTACHMENT_BYTES."""


def _encoded_size(data: bytes) -> int:
    return 4 * ((len(data) + 2) // 3)


def _attachment_parts(attachments):
    """Validate ``(filename, bytes, mimetype)`` tuples and build their MIME parts.

    Content is passed in memory; this module never opens a caller-supplied path.
    """
    checked = []
    for filename, data, mimetype in attachments:
        name = str(filename)
        if (
            not name
            or name != os.path.basename(name)
            or any(char in name for char in "\r\n\"\\/")
            or not isinstance(data, bytes | bytearray)
        ):
            raise ValueError("Invalid attachment")
        maintype, _, subtype = str(mimetype).partition("/")
        if not maintype or not subtype:
            raise ValueError("Invalid attachment type")
        checked.append((name, bytes(data), maintype, subtype))
    if sum(_encoded_size(data) for _, data, _, _ in checked) > MAX_ATTACHMENT_BYTES:
        raise AttachmentTooLarge("Attachments exceed the 25 MB email limit")
    parts = []
    for name, data, maintype, subtype in checked:
        part = MIMEBase(maintype, subtype)
        part.set_payload(data)
        encoders.encode_base64(part)
        part.add_header("Content-Disposition", "attachment", filename=name)
        parts.append(part)
    return parts


def send_email(
    recipient_email,
    subject,
    text_content,
    html_content=None,
    smtp_settings=None,
    attachments=None,
    timeout=None,
    redact=False,
    skip_name_lookup=False,
):
    """
    Generic email sending function.

    Args:
        recipient_email (str): Recipient email address
        subject (str): Email subject
        text_content (str): Plain text content
        html_content (str, optional): HTML content
        smtp_settings (dict, optional): SMTP settings (fetched if not provided)
        attachments (list, optional): ``(filename, bytes, mimetype)`` tuples. Their
            base64 size must not exceed MAX_ATTACHMENT_BYTES; this is checked before
            any connection is made.
        timeout (float, optional): SMTP socket timeout. When omitted the existing
            bound applies (SMTP_TIMEOUT_SECONDS under gthread, the socket default
            elsewhere).
        redact (bool): Background callers set this. Logs then carry exception types
            only, never addresses or server text, and a failure result gains
            ``error_type`` and ``retry_safe``. Retry is safe only when transmission
            has not started or the server explicitly rejected the message.
        skip_name_lookup (bool): Do not look up this computer's own name first, as
            smtplib does. No timeout covers that lookup, it took 70 seconds on one
            macOS host, and its answer is not used: every EHLO here names itself.

    Returns:
        dict: Result dictionary with success status and message
    """

    def failed(message, exc):
        result = {"success": False, "message": message}
        if redact:
            result["error_type"] = type(exc).__name__
            # A lost DATA acknowledgement does not prove rejection. Callers
            # that retry must hold these outcomes for operator reconciliation.
            result["retry_safe"] = not transmission_started or isinstance(
                exc,
                (
                    smtplib.SMTPRecipientsRefused,
                    smtplib.SMTPSenderRefused,
                    smtplib.SMTPDataError,
                    smtplib.SMTPNotSupportedError,
                ),
            )
        return result

    def detail(exc):
        return exc if not redact else type(exc).__name__

    server = None
    transmission_started = False
    try:
        if not smtp_settings:
            smtp_settings = get_smtp_settings()
            if not smtp_settings:
                return {"success": False, "message": "SMTP settings not configured"}

        attachment_parts = _attachment_parts(attachments) if attachments else []

        # Create message
        alternative = MIMEMultipart("alternative")
        if attachment_parts:
            message = MIMEMultipart("mixed")
            message.attach(alternative)
            for part in attachment_parts:
                message.attach(part)
        else:
            message = alternative
        message["Subject"] = subject
        message["From"] = smtp_settings["smtp_from_email"]
        message["To"] = recipient_email

        # Add text content
        text_part = MIMEText(text_content, "plain")
        alternative.attach(text_part)

        # Add HTML content if provided
        if html_content:
            html_part = MIMEText(html_content, "html")
            alternative.attach(html_part)

        # Determine connection method based on port and settings
        smtp_port = smtp_settings["smtp_port"]
        use_tls = smtp_settings.get("smtp_use_tls", True)

        context = mail_tls_context()
        bound = {"timeout": timeout} if timeout is not None else _smtp_timeout_kwargs()
        if skip_name_lookup:
            bound["local_hostname"] = (
                smtp_settings.get("smtp_helo_hostname") or smtp_settings["smtp_server"]
            )

        # Choose connection method based on port
        if smtp_port == 465:
            # Port 465 uses SSL from the start (SMTPS)
            logger.info(f"Using SMTP_SSL for port {smtp_port}")
            server = smtplib.SMTP_SSL(
                smtp_settings["smtp_server"], smtp_port, context=context, **bound
            )
            # Send EHLO after SSL connection
            helo_hostname = smtp_settings.get("smtp_helo_hostname") or smtp_settings["smtp_server"]
            server.ehlo(helo_hostname)
        else:
            # Port 587 or others use SMTP with STARTTLS
            logger.info(f"Using SMTP with STARTTLS for port {smtp_port}")
            server = smtplib.SMTP(smtp_settings["smtp_server"], smtp_port, **bound)

            # Send initial EHLO
            helo_hostname = smtp_settings.get("smtp_helo_hostname") or smtp_settings["smtp_server"]
            server.ehlo(helo_hostname)

            # Enable TLS if configured
            if use_tls:
                server.starttls(context=context)
                # MUST send EHLO again after STARTTLS
                server.ehlo(helo_hostname)

        # Never server.set_debuglevel() here: smtplib prints every command to
        # stderr, and the AUTH line carries the password into the server log.

        # Login and send email
        server.login(smtp_settings["smtp_username"], smtp_settings["smtp_password"])
        transmission_started = True
        server.sendmail(smtp_settings["smtp_from_email"], recipient_email, message.as_string())
        try:
            server.quit()
        except Exception as exc:
            # sendmail has already received acceptance. QUIT is cleanup and
            # cannot turn a successful send into a retryable failure.
            logger.warning("Mail accepted; SMTP QUIT failed: %s", type(exc).__name__)

        if redact:
            logger.info("Email sent successfully")
        else:
            logger.info(f"Email sent successfully to {recipient_email}")
        return {"success": True, "message": "Email sent successfully"}

    except smtplib.SMTPAuthenticationError as e:
        error_msg = "SMTP Authentication failed. Please check your username and password."
        logger.error(f"SMTP Auth Error: {detail(e)}")
        return failed(error_msg, e)
    except smtplib.SMTPServerDisconnected as e:
        error_msg = "SMTP Server disconnected. Please check your server settings."
        logger.error(f"SMTP Disconnected: {detail(e)}")
        return failed(error_msg, e)
    except smtplib.SMTPException as e:
        error_str = str(e)
        logger.error(f"SMTP Exception: {detail(e)}")

        # Provide specific guidance for common Gmail errors
        if "Mail relay denied" in error_str and "smtp-relay.gmail.com" in smtp_settings.get(
            "smtp_server", ""
        ):
            error_msg = GMAIL_RELAY_DENIED_MESSAGE
        elif "Authentication failed" in error_str:
            error_msg = "SMTP Authentication failed. For Gmail, use App Password instead of regular password."
        else:
            error_msg = f"SMTP Error: {error_str}"

        return failed(error_msg, e)
    except ssl.SSLCertVerificationError as e:
        if redact:
            logger.error(f"Mail server certificate could not be verified: {detail(e)}")
        else:
            logger.exception(f"Mail server certificate could not be verified: {e}")
        return failed(CERTIFICATE_UNVERIFIED_MESSAGE, e)
    except AttachmentTooLarge as e:
        logger.error(f"Email not sent: {detail(e)}")
        return failed(str(e), e)
    except Exception as e:
        if timeout is not None and isinstance(e, TimeoutError):
            logger.error(f"Email sending timed out after {timeout}s: {detail(e)}")
            return failed(MAIL_SERVER_UNREACHABLE_MESSAGE, e)
        if _timed_out(e):
            logger.error(f"Email sending timed out after {SMTP_TIMEOUT_SECONDS}s: {detail(e)}")
            return failed(MAIL_SERVER_UNREACHABLE_MESSAGE, e)
        if redact:
            logger.error(f"Email sending failed: {detail(e)}")
            return failed("Failed to send email", e)
        error_msg = f"Failed to send email: {str(e)}"
        logger.exception(f"Email sending failed: {e}")
        return {"success": False, "message": error_msg}
    finally:
        _close_quietly(server)


def validate_smtp_settings(smtp_settings):
    """
    Validate SMTP settings without sending an email.

    Args:
        smtp_settings (dict): SMTP configuration

    Returns:
        dict: Validation result
    """
    server = None
    try:
        required_fields = [
            "smtp_server",
            "smtp_port",
            "smtp_username",
            "smtp_password",
            "smtp_from_email",
        ]
        missing_fields = [field for field in required_fields if not smtp_settings.get(field)]

        if missing_fields:
            return {
                "success": False,
                "message": f"Missing required fields: {', '.join(missing_fields)}",
            }

        # Test connection without sending email
        smtp_port = smtp_settings["smtp_port"]
        use_tls = smtp_settings.get("smtp_use_tls", True)

        context = mail_tls_context()

        # Choose connection method based on port
        if smtp_port == 465:
            # Port 465 uses SSL from the start (SMTPS)
            server = smtplib.SMTP_SSL(
                smtp_settings["smtp_server"], smtp_port, context=context, **_smtp_timeout_kwargs()
            )
            # Send EHLO after SSL connection
            helo_hostname = smtp_settings.get("smtp_helo_hostname") or smtp_settings["smtp_server"]
            server.ehlo(helo_hostname)
        else:
            # Port 587 or others use SMTP with STARTTLS
            server = smtplib.SMTP(smtp_settings["smtp_server"], smtp_port, **_smtp_timeout_kwargs())

            # Send initial EHLO
            helo_hostname = smtp_settings.get("smtp_helo_hostname") or smtp_settings["smtp_server"]
            server.ehlo(helo_hostname)

            # Enable TLS if configured
            if use_tls:
                server.starttls(context=context)
                # MUST send EHLO again after STARTTLS
                server.ehlo(helo_hostname)

        server.login(smtp_settings["smtp_username"], smtp_settings["smtp_password"])
        server.quit()

        return {"success": True, "message": "SMTP connection successful"}

    except ssl.SSLCertVerificationError as e:
        logger.exception(f"Mail server certificate could not be verified: {e}")
        return {"success": False, "message": CERTIFICATE_UNVERIFIED_MESSAGE}
    except Exception as e:
        if _timed_out(e):
            return {"success": False, "message": MAIL_SERVER_UNREACHABLE_MESSAGE}
        return {"success": False, "message": f"SMTP validation failed: {str(e)}"}
    finally:
        _close_quietly(server)
