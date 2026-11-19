"""Google Docs integration (service account).

Inactive until credentials.json - a service-account key (Google Cloud Console >
IAM & Admin > Service Accounts > Keys) - is placed next to the program. It is
fully non-interactive: no browser, no sign-in.

A service account has no storage of its own, so it cannot own new files on a
personal Drive. What it can do is edit a document that someone else owns and
has opened to it as an editor. That is how the finished protocol gets out: each
meeting adds a tab (named by the date) to one shared document per profile.
Live-transcript documents are created through the same account and shared with
the address stored in the profile.
"""
import json
import re

from . import settings
from .paths import ROOT

SERVICE_ACCOUNT_PATH = ROOT / "credentials.json"
SCOPES = ["https://www.googleapis.com/auth/documents", "https://www.googleapis.com/auth/drive"]


def is_configured() -> bool:
    """Only means the key file is present - not that Google is actually
    reachable or that the APIs are switched on. Use check_access() for that."""
    return SERVICE_ACCOUNT_PATH.exists()


def service_account_email() -> str:
    """The address a shared document must be opened to as an editor."""
    try:
        return json.loads(SERVICE_ACCOUNT_PATH.read_text(encoding="utf-8")).get(
            "client_email", "")
    except Exception:
        return ""


def doc_id_from_link(link: str) -> str | None:
    m = re.search(r"/document/d/([-\w]{20,})", link or "")
    return m.group(1) if m else None


def describe_error(exc: Exception) -> str:
    """Turns Google's raw failures into something a person can act on."""
    text = str(exc)

    if "Unable to find the server" in text or "getaddrinfo" in text or "Name or service not known" in text:
        return ("Серверы Google недоступны с этого компьютера (не резолвится адрес). "
                "Обычно это блокировка или выключенный VPN — включите VPN и попробуйте снова.")
    if "SERVICE_DISABLED" in text or "has not been used in project" in text:
        api = "Google Docs API"
        if "drive.googleapis.com" in text:
            api = "Google Drive API"
        url = ""
        for marker in ("https://console.developers.google.com/apis/api/",
                       "https://console.cloud.google.com/apis/api/"):
            if marker in text:
                tail = text.split(marker, 1)[1]
                url = marker + tail.split('"')[0].split(" ")[0].rstrip(".,")
                break
        hint = f"\nСсылка для включения:\n{url}" if url else ""
        return (f"В вашем проекте Google Cloud не включён {api}. "
                f"Его нужно включить один раз кнопкой Enable.{hint}")
    if "invalid_grant" in text or "Invalid JWT" in text:
        return ("Ключ доступа отклонён Google. Проверьте, что credentials.json не просрочен "
                "и что на компьютере правильное системное время.")
    if ("storageQuotaExceeded" in text or "storage quota has been exceeded" in text
            or "The caller does not have permission" in text):
        return ("У сервисного аккаунта нет собственного места на Google Диске — он не "
                "может создавать новые файлы. Создайте документ сами и откройте его "
                "как редактору для адреса " + (service_account_email() or "сервисного аккаунта") +
                ": дописывать в него он может.")
    if "Requested entity was not found" in text or "404" in text[:80]:
        who = service_account_email()
        share = f" Откройте доступ редактора для адреса: {who}" if who else ""
        return "Документ не найден или к нему нет доступа. Проверьте ссылку." + share
    if '"code": 403' in text or "insufficientPermissions" in text or "403" in text[:80]:
        return ("Google отказал в доступе (403). Не хватает прав на документ или папку, "
                "либо нужный API не включён в проекте.")
    return f"Google вернул ошибку: {text[:300]}"


def _get_credentials():
    from google.oauth2.service_account import Credentials
    return Credentials.from_service_account_file(str(SERVICE_ACCOUNT_PATH), scopes=SCOPES)


def check_access():
    """Real test of the key: Google must accept it. Returns (ok, message).

    Creating and deleting a throwaway document would fail for a reason that
    does not matter here (a service account cannot own files), so the check
    stops at the token; access to a particular document is tested separately.
    """
    if not is_configured():
        return False, "Файл ключа не найден (credentials.json рядом с программой)."
    try:
        from google.auth.transport.requests import Request
        _get_credentials().refresh(Request())
    except Exception as e:
        return False, describe_error(e)
    return True, ("Ключ принят Google. Доступ к документу проверяется кнопкой "
                  "«Проверить доступ» в профиле. Документ должен быть открыт как "
                  f"редактору для: {service_account_email()}")


def check_doc(doc_link: str) -> tuple[bool, str]:
    """Read-only test that the document exists and is open to this account."""
    from googleapiclient.discovery import build

    doc_id = doc_id_from_link(doc_link)
    if not doc_id:
        return False, "Ссылку на документ не разобрать."
    try:
        service = build("docs", "v1", credentials=_get_credentials())
        doc = service.documents().get(documentId=doc_id, includeTabsContent=True).execute()
    except Exception as e:
        return False, describe_error(e)
    tabs = len(doc.get("tabs") or [])
    return True, f"Доступ есть: «{doc.get('title', '')}», вкладок: {tabs}."


def create_doc(title: str, folder_id: str | None = None,
               share_email: str | None = None) -> str:
    """Creates a Google Doc with the given title, returns its URL.

    Created through Drive rather than Docs so it can be placed straight into
    the configured folder - creating it first and moving it afterwards would
    leave a stray document behind whenever the move failed. The folder and the
    address to share with come from the active profile unless given.
    """
    from googleapiclient.discovery import build

    drive = build("drive", "v3", credentials=_get_credentials())

    body = {"name": title, "mimeType": "application/vnd.google-apps.document"}
    folder = folder_id if folder_id is not None else settings.folder_id()
    if folder:
        body["parents"] = [folder]

    doc_id = drive.files().create(
        body=body, fields="id", supportsAllDrives=True).execute()["id"]

    # A service account owns what it creates, so the person has to be invited
    # explicitly or the document simply will not show up in their Drive.
    email = share_email if share_email is not None else settings.share_email()
    if email:
        try:
            drive.permissions().create(
                fileId=doc_id,
                body={"type": "user", "role": "writer", "emailAddress": email},
                fields="id",
                sendNotificationEmail=False,
                supportsAllDrives=True,
            ).execute()
        except Exception:
            pass  # the document exists; sharing is a convenience on top

    return f"https://docs.google.com/document/d/{doc_id}/edit"


def append_text(doc_url: str, text: str):
    from googleapiclient.discovery import build

    doc_id = doc_url.split("/d/")[1].split("/")[0]
    service = build("docs", "v1", credentials=_get_credentials())
    doc = service.documents().get(documentId=doc_id).execute()
    end_index = doc["body"]["content"][-1]["endIndex"] - 1
    service.documents().batchUpdate(
        documentId=doc_id,
        body={"requests": [{"insertText": {"location": {"index": end_index}, "text": text}}]},
    ).execute()


def _existing_tab_titles(service, doc_id) -> set:
    try:
        doc = service.documents().get(documentId=doc_id, includeTabsContent=True).execute()
    except Exception:
        return set()
    titles = set()

    def walk(tabs):
        for t in tabs or []:
            titles.add((t.get("tabProperties") or {}).get("title", ""))
            walk(t.get("childTabs"))
    walk(doc.get("tabs"))
    return titles


def add_tab(doc_link: str, title: str, text: str) -> tuple[str, str]:
    """Adds a new tab at the very top of an existing document and puts the
    text into it, unformatted, exactly as given. Returns (link to the tab, the
    title it ended up with). A second meeting on the same day gets the time
    appended instead of a duplicate title."""
    from googleapiclient.discovery import build

    doc_id = doc_id_from_link(doc_link)
    if not doc_id:
        raise ValueError("Ссылку на документ не разобрать: ожидается "
                         "https://docs.google.com/document/d/…")
    service = build("docs", "v1", credentials=_get_credentials())
    taken = _existing_tab_titles(service, doc_id)
    final = title
    if final in taken:
        from datetime import datetime
        final = f"{title} {datetime.now().strftime('%H.%M')}"

    reply = service.documents().batchUpdate(documentId=doc_id, body={"requests": [
        {"addDocumentTab": {"tabProperties": {"title": final, "index": 0}}}]}).execute()
    tab_id = reply["replies"][0]["addDocumentTab"]["tabProperties"]["tabId"]

    service.documents().batchUpdate(documentId=doc_id, body={"requests": [
        {"insertText": {"location": {"index": 1, "tabId": tab_id}, "text": text}}]}).execute()
    return f"https://docs.google.com/document/d/{doc_id}/edit?tab={tab_id}", final
