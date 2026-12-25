"""Click handler: the AWS Lambda function behind Hoverbot's link.

Designed for a Lambda function URL (payload format 2.0). On GET /gift it:
  1. throttles each visitor to one gift per THROTTLE_SECONDS (DynamoDB),
  2. picks a gift from config/gifts.yaml,
  3. sends a repository_dispatch event to GitHub (event_type "gift"),
  4. returns a small page showing the gift, which redirects to the gift wall.
Any other path redirects to the repository.

Configuration (environment variables, set by the infrastructure):
  GITHUB_REPO         owner/name of the gift repository
  BRANCH              branch the README lives on (default: main)
  THROTTLE_TABLE      DynamoDB table name; partition key "pk" (string),
                      TTL attribute "expires_at" (number)
  TOKEN_PARAMETER     SSM Parameter Store name of a SecureString holding the
                      GitHub fine-grained token
  THROTTLE_SECONDS    optional, default 60
  IP_HASH_SALT        optional; mixed into the visitor hash so raw IPs are never stored

Handler entry point: app.click_handler.lambda_handler
The deployment package needs this app/ folder, config/gifts.yaml and PyYAML.
boto3 is provided by the Lambda Python runtime.
"""

import hashlib
import html
import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from string import Template

from app.gifts import load_config, random_gift

TEMPLATE = Template((Path(__file__).parent / "templates" / "gift_page.html").read_text(encoding="utf-8"))


@dataclass(frozen=True)
class Settings:
    github_repo: str
    branch: str
    throttle_table: str
    token_parameter: str
    throttle_seconds: int
    ip_hash_salt: str

    @classmethod
    def from_env(cls, env=os.environ):
        return cls(
            github_repo=env["GITHUB_REPO"],
            branch=env.get("BRANCH", "main"),
            throttle_table=env["THROTTLE_TABLE"],
            token_parameter=env["TOKEN_PARAMETER"],
            throttle_seconds=int(env.get("THROTTLE_SECONDS", "60")),
            ip_hash_salt=env.get("IP_HASH_SALT", ""),
        )

    @property
    def repo_url(self):
        return f"https://github.com/{self.github_repo}"

    @property
    def assets_url(self):
        return f"https://raw.githubusercontent.com/{self.github_repo}/{self.branch}/assets"


# ---------------------------------------------------------------- dependencies


class DynamoThrottle:
    """One gift per visitor per window, using a conditional write.

    DynamoDB's TTL deletes expired items only eventually, so the condition also
    checks the stored expiry time itself.
    """

    def __init__(self, client, table):
        self.client = client
        self.table = table

    def allow(self, key, now, window_seconds):
        try:
            self.client.put_item(
                TableName=self.table,
                Item={"pk": {"S": key}, "expires_at": {"N": str(now + window_seconds)}},
                ConditionExpression="attribute_not_exists(pk) OR expires_at < :now",
                ExpressionAttributeValues={":now": {"N": str(now)}},
            )
            return True
        except self.client.exceptions.ConditionalCheckFailedException:
            return False


class GitHubDispatcher:
    """Sends repository_dispatch events. Returns the HTTP status (204 = accepted)."""

    def __init__(self, repo, token_provider, timeout=5):
        self.url = f"https://api.github.com/repos/{repo}/dispatches"
        self.token_provider = token_provider
        self.timeout = timeout

    def dispatch(self, gift_id):
        body = json.dumps({"event_type": "gift", "client_payload": {"gift": gift_id}}).encode()
        request = urllib.request.Request(
            self.url,
            data=body,
            method="POST",
            headers={
                "Authorization": f"Bearer {self.token_provider()}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "hoverbot-lambda",
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return response.status
        except urllib.error.HTTPError as err:
            return err.code
        except urllib.error.URLError:
            return 0


def ssm_token_provider(parameter_name):
    """Fetch the token once per Lambda container and keep it in memory."""
    cache = {}

    def provide():
        if "token" not in cache:
            import boto3  # available in the Lambda runtime; not needed for tests

            response = boto3.client("ssm").get_parameter(Name=parameter_name, WithDecryption=True)
            cache["token"] = response["Parameter"]["Value"]
        return cache["token"]

    return provide


# ---------------------------------------------------------------- core logic


def visitor_key(source_ip, salt):
    """Stable, non-reversible visitor id; raw IP addresses are never stored."""
    digest = hashlib.sha256(f"{salt}:{source_ip}".encode()).hexdigest()[:32]
    return f"visitor#{digest}"


def log(event, **fields):
    print(json.dumps({"event": event, **fields}))


def page(settings, status, heading, message, gift=None):
    if gift:
        image_url, width, alt = f"{settings.assets_url}/{gift['image'].removeprefix('assets/')}", 128, gift["name"]
    else:
        image_url, width, alt = f"{settings.assets_url}/character.png", 200, "Hoverbot"
    body = TEMPLATE.substitute(
        wall_url=html.escape(f"{settings.repo_url}#gift-wall"),
        image_url=html.escape(image_url),
        image_width=width,
        image_alt=html.escape(alt),
        heading=html.escape(heading),
        message=html.escape(message),
    )
    return {
        "statusCode": status,
        "headers": {"Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store"},
        "body": body,
    }


def redirect(location):
    return {"statusCode": 302, "headers": {"Location": location, "Cache-Control": "no-store"}, "body": ""}


def handle(event, settings, throttle, dispatcher, config, now=None, request_id=""):
    now = int(now if now is not None else time.time())
    http = event.get("requestContext", {}).get("http", {})
    method = http.get("method", "GET")
    path = event.get("rawPath", "/")

    if path != "/gift":
        return redirect(settings.repo_url)
    if method != "GET":
        return {"statusCode": 405, "headers": {"Allow": "GET"}, "body": ""}

    key = visitor_key(http.get("sourceIp", "unknown"), settings.ip_hash_salt)
    if not throttle.allow(key, now, settings.throttle_seconds):
        log("throttled", request_id=request_id)
        return page(settings, 429, "Hold on!", "Hoverbot is still out delivering your last gift. Try again in a minute!")

    gift = random_gift(config)
    status = dispatcher.dispatch(gift["id"])
    if status != 204:
        log("dispatch_failed", request_id=request_id, github_status=status)
        return page(settings, 502, "Hoverbot couldn't take off", "Something went wrong on the way. Please try again later.")

    log("gift_dispatched", request_id=request_id, gift=gift["id"])
    return page(
        settings,
        200,
        "A gift for you!",
        f"Hoverbot is bringing you {gift['name']}. {gift['message']} You'll appear on the gift wall in about a minute.",
        gift=gift,
    )


# ---------------------------------------------------------------- Lambda entry


_deps = {}


def _dependencies():
    """Built once per Lambda container (cold start), then reused."""
    if not _deps:
        import boto3

        settings = Settings.from_env()
        _deps.update(
            settings=settings,
            config=load_config(),
            throttle=DynamoThrottle(boto3.client("dynamodb"), settings.throttle_table),
            dispatcher=GitHubDispatcher(settings.github_repo, ssm_token_provider(settings.token_parameter)),
        )
    return _deps


def lambda_handler(event, context):
    deps = _dependencies()
    return handle(
        event,
        deps["settings"],
        deps["throttle"],
        deps["dispatcher"],
        deps["config"],
        request_id=getattr(context, "aws_request_id", ""),
    )
