from allauth.account.adapter import DefaultAccountAdapter


class NoPublicSignupAccountAdapter(DefaultAccountAdapter):
    """
    Closes allauth's ordinary /accounts/signup/ flow. Public registration
    only happens through the dedicated Family-admin verified-email flow
    starting at '/'.
    """

    def is_open_for_signup(self, request):
        return False

    def add_message(
        self, request, level, message_template=None, message_context=None,
        extra_tags="", message=None,
    ):
        if message_template == "account/messages/logged_in.txt":
            request.session["show_sign_in_confirmation"] = True
            return
        return super().add_message(
            request, level, message_template=message_template,
            message_context=message_context, extra_tags=extra_tags,
            message=message,
        )
