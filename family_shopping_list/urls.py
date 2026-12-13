"""
URL configuration for family_shopping_list project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.1/topics/http/urls/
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
from django.contrib import admin
from django.urls import include, path
from shopping_list import invitation_views, registration_views
from django.contrib.auth import views as auth_views
from django.conf import settings
from django.conf.urls.static import static
from django.contrib.staticfiles.storage import staticfiles_storage
from django.views.generic.base import RedirectView


class FaviconRedirectView(RedirectView):
    permanent = False

    def get_redirect_url(self, *args, **kwargs):
        # Resolved per-request so it works whether or not a staticfiles
        # manifest has been generated yet (e.g. under the test runner).
        return staticfiles_storage.url('images/favicons/favicon.ico')


urlpatterns = [
    path('', registration_views.HomeView.as_view(), name='logged_out_homepage'), # noqa
    path(
        'register/',
        registration_views.RegistrationStartView.as_view(),
        name='registration_start',
    ),
    path(
        'register/family/',
        registration_views.FamilyRegistrationRequestView.as_view(),
        name='family_registration_request',
    ),
    path(
        'register/solo/',
        registration_views.SoloRegistrationRequestView.as_view(),
        name='solo_registration_request',
    ),
    path(
        'families/choose/',
        registration_views.FamilyChooserView.as_view(),
        name='family_chooser',
    ),
    path(
        'register/check-email/',
        registration_views.registration_check_email,
        name='registration_check_email',
    ),
    path(
        'register/verify/<str:token>/',
        registration_views.RegistrationCompletionView.as_view(),
        name='registration_complete',
    ),
    path(
        'invitations/accept/<str:token>/',
        invitation_views.MemberInvitationCompletionView.as_view(),
        name='member_invitation_accept',
    ),
    path(
        'first-login/change-password/',
        invitation_views.ForcePasswordChangeView.as_view(),
        name='force_password_change',
    ),
    path(
        'welcome_page/',
        RedirectView.as_view(pattern_name='logged_out_homepage', permanent=False), # noqa
    ),
    path('families/<slug:family_slug>/', include('shopping_list.urls')), # noqa
    path('favicon.ico', FaviconRedirectView.as_view()),
    path("accounts/", include("allauth.urls")),
    path(
        'accounts/password_change/',
        auth_views.PasswordChangeView.as_view(
            template_name='account/app_password_change.html',
        ),
        name='account_change_password'
    ),
    path(
        'accounts/password_change/done/',
        auth_views.PasswordChangeDoneView.as_view(
            template_name='account/app_password_change_done.html',
        ),
        name='password_change_done'
    ),
    path('admin/', admin.site.urls),
    path('summernote/', include('django_summernote.urls')),

    path("api/v1/", include("shopping_list.api.urls")),
]

if settings.DEBUG:
    urlpatterns += static(
        settings.STATIC_URL,
        document_root=settings.STATIC_ROOT
    )
    urlpatterns += static(
        settings.MEDIA_URL,
        document_root=settings.MEDIA_ROOT
    )
