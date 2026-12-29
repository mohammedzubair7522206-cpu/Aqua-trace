"""Server-side permission checks for every staff page and action."""
from functools import wraps

from django.contrib.auth.views import redirect_to_login
from django.shortcuts import render

from .services import get_user_profile


def role_required(*allowed_roles):
    """Allow only authenticated users whose Profile.role is in allowed_roles.

    Anonymous users are sent to /login/.
    Signed-in users without the required role get HTTP 403 'Access denied'.
    """

    def decorator(view_func):
        @wraps(view_func)
        def _wrapped(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect_to_login(request.get_full_path())

            profile = get_user_profile(request.user)
            if profile and profile.role in allowed_roles:
                return view_func(request, *args, **kwargs)

            return render(
                request,
                "water/access_denied.html",
                {
                    "reason": "Your account role does not have permission to open this page.",
                },
                status=403,
            )

        return _wrapped

    return decorator


def user_can_access_tank(user, tank):
    """Return True if Admin, or if Officer assigned to that tank's zone."""
    profile = get_user_profile(user)
    if not profile:
        return False
    if profile.role == "admin":
        return True
    if profile.role == "officer" and profile.zone_id == tank.zone_id:
        return True
    return False
