from django.shortcuts import render


def forbidden(request, exception=None):
    message = str(exception) if exception and str(exception) else "You don't have access to this page."
    return render(request, "errors/error.html", {"code": 403, "title": "Not allowed", "message": message}, status=403)


def not_found(request, exception=None):
    return render(request, "errors/error.html", {"code": 404, "title": "Page not found", "message": "This page doesn't exist or was moved."}, status=404)


def server_error(request):
    return render(request, "errors/error.html", {"code": 500, "title": "Something went wrong", "message": "The error was logged. Try again in a moment."}, status=500)
