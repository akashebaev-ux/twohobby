"""
URL configuration for config project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.0/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import path, include
from django.utils import timezone
from django.views.decorators.http import last_modified
from django.views.i18n import JavaScriptCatalog

from rides.basemap import basemap

# Script translations only change with a deploy.
DEPLOYED_AT = timezone.now()

urlpatterns = [
    path("maps/almaty.pmtiles", basemap, name="basemap"),
    # Language switcher (POST) and translations for scripts.
    path("i18n/", include("django.conf.urls.i18n")),
    path(
        "jsi18n/",
        last_modified(lambda request, **kwargs: DEPLOYED_AT)(
            JavaScriptCatalog.as_view()
        ),
        name="javascript-catalog",
    ),
    path("", include('profiles.urls'), name='profile-urls'),
    path('accounts/', include('allauth.urls')),
    path('admin/', admin.site.urls),
    path("chat/", include("chat.urls")),
    path("matches/", include("matches.urls")),
    path("rides/", include("rides.urls")),
    path("legal/", include("legal.urls")),
]

urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
