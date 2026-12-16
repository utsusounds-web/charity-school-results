import socket
from urllib.parse import urlparse

from django.conf import settings


def _private(ip):
    return (
        ip.startswith("192.168.")
        or ip.startswith("10.")
        or any(ip.startswith(f"172.{n}.") for n in range(16, 32))
    )


def lan_ip():
    try:
        hostname = socket.gethostname()
        for ip in socket.gethostbyname_ex(hostname)[2]:
            if _private(ip):
                return ip
    except OSError:
        pass
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("10.255.255.255", 1))
            ip = sock.getsockname()[0]
            if _private(ip):
                return ip
    except OSError:
        pass
    return "127.0.0.1"


def _url_for(host):
    scheme = "https" if settings.USE_HTTPS else "http"
    port = settings.SERVER["https_port"] if settings.USE_HTTPS else settings.SERVER["port"]
    if str(port) in ("443", "80"):
        return f"{scheme}://{host}"
    return f"{scheme}://{host}:{port}"


def server_base_url(request=None):
    override = getattr(settings, "PUBLIC_BASE_URL", "") or ""
    if override:
        return override.rstrip("/")
    if settings.USE_HTTPS:
        return _url_for(settings.SERVER["lan_hostname"])
    if request is not None:
        host = request.get_host().split(":")[0]
        if host not in ("127.0.0.1", "localhost", "testserver") and not host.startswith("192.168."):
            return f"{request.scheme}://{request.get_host()}".rstrip("/")
    return _url_for(lan_ip())


def ip_base_url():
    override = getattr(settings, "PUBLIC_BASE_URL", "") or ""
    if override:
        return override.rstrip("/")
    return _url_for(lan_ip())


def mobile_url(request=None):
    return server_base_url(request) + "/m/"


def mobile_ip_url():
    return ip_base_url() + "/m/"


def mobile_join_url(request=None):
    """Direct link where a new teacher creates an account."""
    return server_base_url(request) + "/m/join/"


def mobile_join_ip_url():
    return ip_base_url() + "/m/join/"


def teacher_share_url(request, school):
    """Best link to hand a teacher nearby: the join page when self
    registration is on, otherwise the portal sign-in page."""
    if getattr(school, "teacher_signup_code_hash", ""):
        return mobile_join_url(request)
    return mobile_url(request)


def teacher_share_text(school_name, url):
    name = (school_name or "").strip() or "CHERITH SCHOOLS"
    return (
        f"Join {name} teacher portal: connect to the school Wi-Fi, then open {url}. "
        "Ask the school administrator privately for the sign-up code or your account login."
    )


def qr_png_bytes(data):
    import io

    import qrcode

    qr = qrcode.QRCode(box_size=8, border=2)
    qr.add_data(data)
    qr.make(fit=True)
    image = qr.make_image(fill_color="#0b2545", back_color="white")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def valid_media_path(relative_path, root):
    import os

    root = os.path.abspath(root)
    candidate = os.path.abspath(os.path.join(root, relative_path))
    return os.path.commonpath([root, candidate]) == root and os.path.isfile(candidate)


MAX_LOGO_BYTES = 4 * 1024 * 1024


def active_logo_url(school, cache_buster):
    return f"/branding/logo/?v={cache_buster}"


def activate_logo(logo):
    """Make a stored logo the school's current logo."""
    from .models import SchoolSettings

    school = SchoolSettings.get()
    school.logo = logo.image.name
    school.save(update_fields=["logo", "updated_at"])
    return school


def store_logo(upload, label=""):
    """Validate and store one uploaded logo, then make it active."""
    from .models import SchoolLogo

    if upload.size > MAX_LOGO_BYTES:
        raise ValueError("That image is larger than 4 MB. Use a smaller file.")
    if not (upload.content_type or "").startswith("image/"):
        raise ValueError("Upload a PNG, JPG or GIF image.")
    logo = SchoolLogo.objects.create(image=upload, label=label.strip()[:80])
    try:
        rotate_logo_storage(logo, 0)  # normalise EXIF orientation on upload
    except Exception:
        pass
    activate_logo(logo)
    return logo


def _rotate_file(path, degrees):
    from PIL import Image, ImageOps

    with Image.open(path) as image:
        image_format = (image.format or "PNG").upper()
        upright = ImageOps.exif_transpose(image)
        rotated = upright.rotate(-degrees, expand=True) if degrees else upright
        save_options = {"quality": 92} if image_format in ("JPEG", "JPG") else {}
        if image_format in ("JPEG", "JPG") and rotated.mode not in ("RGB", "L"):
            rotated = rotated.convert("RGB")
        rotated.save(path, format=image_format, **save_options)


def rotate_logo_storage(logo, degrees):
    """Rotate the stored image clockwise; every consumer sees the new file."""
    if degrees % 360 == 0:
        path = logo.image.path
        _rotate_file(path, 0)
        return logo
    _rotate_file(logo.image.path, degrees % 360)
    return logo


def remove_logo(logo):
    from .models import SchoolSettings, SchoolLogo

    school = SchoolSettings.get()
    was_active = bool(school.logo) and school.logo.name == logo.image.name
    image = logo.image
    logo.delete()
    if image:
        image.storage.delete(image.name)
    if was_active:
        replacement = SchoolLogo.objects.first()
        if replacement:
            activate_logo(replacement)
        else:
            school.logo = ""
            school.save(update_fields=["logo", "updated_at"])
