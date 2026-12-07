"""Administration du modèle User personnalisé (spec 05 §4).

Le modèle remplace `is_active` par une propriété dérivée de `status` et
utilise un formulaire de création dédié : ces tests garantissent que les
pages d'admin continuent de s'afficher.
"""

import pytest
from django.urls import reverse

from accounts.models import User, UserStatus


@pytest.fixture
def admin_client_mfp(client, db):
    admin = User.objects.create_superuser(username="admin", password="mot-de-passe-admin-1")
    client.force_login(admin)
    return client, admin


@pytest.mark.django_db
@pytest.mark.parametrize(
    "url_name",
    ["admin:index", "admin:accounts_user_changelist", "admin:accounts_user_add"],
)
def test_les_pages_dadmin_saffichent(admin_client_mfp, url_name):
    client, _ = admin_client_mfp

    assert client.get(reverse(url_name)).status_code == 200


@pytest.mark.django_db
def test_la_page_de_modification_saffiche(admin_client_mfp):
    client, admin = admin_client_mfp

    response = client.get(reverse("admin:accounts_user_change", args=[admin.pk]))

    assert response.status_code == 200


@pytest.mark.django_db
def test_le_hash_du_mot_de_passe_nest_jamais_rendu(admin_client_mfp):
    client, admin = admin_client_mfp

    response = client.get(reverse("admin:accounts_user_change", args=[admin.pk]))

    assert admin.password not in response.content.decode()


@pytest.mark.django_db
def test_creation_dun_utilisateur_depuis_ladmin(admin_client_mfp):
    client, _ = admin_client_mfp

    response = client.post(
        reverse("admin:accounts_user_add"),
        {
            "username": "Nouveau",
            "email": "",
            "first_name": "",
            "last_name": "",
            "status": UserStatus.PENDING,
            "usable_password": "true",
            "password1": "un-mot-de-passe-solide-1",
            "password2": "un-mot-de-passe-solide-1",
        },
    )

    assert response.status_code == 302
    created = User.objects.get(username="Nouveau")
    assert created.normalized_username == "nouveau"
    assert created.status == UserStatus.PENDING


@pytest.mark.django_db
def test_acceptation_dune_demande_depuis_ladmin(
    admin_client_mfp, django_capture_on_commit_callbacks
):
    from accounts.models import RegistrationRequest

    demande = RegistrationRequest(
        first_name="Téo", last_name="Maitrot", username="teo", email="teo@example.com"
    )
    demande.set_password("un-mot-de-passe-solide-1")
    demande.save()

    client, _ = admin_client_mfp
    with django_capture_on_commit_callbacks(execute=True):
        client.post(
            reverse("admin:accounts_registrationrequest_changelist"),
            {"action": "accept_requests", "_selected_action": [str(demande.pk)]},
            follow=True,
        )

    created = User.objects.get(normalized_username="teo")
    assert created.status == UserStatus.ACTIVE
    assert created.check_password("un-mot-de-passe-solide-1")
    assert RegistrationRequest.objects.count() == 0


@pytest.mark.django_db
def test_refus_dune_demande_depuis_ladmin(admin_client_mfp, django_capture_on_commit_callbacks):
    from accounts.models import RegistrationRequest

    demande = RegistrationRequest(first_name="Téo", last_name="Maitrot", username="teo")
    demande.set_password("un-mot-de-passe-solide-1")
    demande.save()

    client, _ = admin_client_mfp
    with django_capture_on_commit_callbacks(execute=True):
        client.post(
            reverse("admin:accounts_registrationrequest_changelist"),
            {"action": "reject_requests", "_selected_action": [str(demande.pk)]},
            follow=True,
        )

    assert RegistrationRequest.objects.count() == 0
    assert User.objects.filter(normalized_username="teo").exists() is False


@pytest.mark.django_db
def test_la_liste_des_demandes_saffiche(admin_client_mfp):
    client, _ = admin_client_mfp

    response = client.get(reverse("admin:accounts_registrationrequest_changelist"))

    assert response.status_code == 200


@pytest.mark.django_db
def test_le_hash_dune_demande_nest_pas_affiche(admin_client_mfp):
    from accounts.models import RegistrationRequest

    demande = RegistrationRequest(first_name="Téo", last_name="Maitrot", username="teo")
    demande.set_password("un-mot-de-passe-solide-1")
    demande.save()

    client, _ = admin_client_mfp
    response = client.get(reverse("admin:accounts_registrationrequest_change", args=[demande.pk]))

    assert demande.password not in response.content.decode()


@pytest.mark.django_db
def test_la_suspension_revoque_les_sessions(admin_client_mfp):
    from django.conf import settings
    from rest_framework.test import APIClient

    from accounts.services.sessions import build_refresh_token

    client, _ = admin_client_mfp
    cible = User.objects.create_user(
        username="teo", password="un-mot-de-passe-solide-1", status=UserStatus.ACTIVE
    )

    session = APIClient()
    session.cookies[settings.AUTH_COOKIE_ACCESS_NAME] = str(build_refresh_token(cible).access_token)
    assert session.get(reverse("api-v1:auth:me")).status_code == 200

    client.post(
        reverse("admin:accounts_user_changelist"),
        {"action": "suspend_accounts", "_selected_action": [str(cible.pk)]},
        follow=True,
    )

    cible.refresh_from_db()
    assert cible.status == UserStatus.SUSPENDED
    # La suspension coupe les sessions en cours, pas seulement les connexions
    # futures (spec 05 §2).
    assert session.get(reverse("api-v1:auth:me")).status_code == 401


@pytest.mark.django_db
def test_forcer_la_reinitialisation_envoie_un_lien(admin_client_mfp):
    from django.core import mail

    client, _ = admin_client_mfp
    cible = User.objects.create_user(
        username="teo",
        password="un-mot-de-passe-solide-1",
        status=UserStatus.ACTIVE,
        email="teo@example.com",
    )

    client.post(
        reverse("admin:accounts_user_changelist"),
        {"action": "force_password_reset", "_selected_action": [str(cible.pk)]},
        follow=True,
    )

    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == ["teo@example.com"]


@pytest.mark.django_db
def test_forcer_la_reinitialisation_sans_email_bloque_le_mot_de_passe(admin_client_mfp):
    client, _ = admin_client_mfp
    cible = User.objects.create_user(
        username="teo", password="un-mot-de-passe-solide-1", status=UserStatus.ACTIVE
    )

    client.post(
        reverse("admin:accounts_user_changelist"),
        {"action": "force_password_reset", "_selected_action": [str(cible.pk)]},
        follow=True,
    )

    cible.refresh_from_db()
    assert cible.has_usable_password() is False


@pytest.mark.django_db
def test_action_dactivation_des_comptes(admin_client_mfp):
    client, _ = admin_client_mfp
    pending = User.objects.create_user(username="teo", password="un-mot-de-passe-1")

    client.post(
        reverse("admin:accounts_user_changelist"),
        {"action": "activate_accounts", "_selected_action": [str(pending.pk)]},
        follow=True,
    )

    pending.refresh_from_db()
    assert pending.status == UserStatus.ACTIVE


# --- Recours quand l'email est indisponible -----------------------------------


@pytest.fixture
def membre(db) -> User:
    return User.objects.create_user(
        username="nico",
        password="son-ancien-mot-de-passe-1",
        status=UserStatus.ACTIVE,
    )


def _executer_action(client, action: str, user: User):
    return client.post(
        reverse("admin:accounts_user_changelist"),
        {"action": action, "_selected_action": [str(user.pk)]},
        follow=True,
    )


class TestLienDeReinitialisation:
    """Transmettre un lien plutôt que choisir un mot de passe.

    Quand l'email ne part pas — domaine non vérifié, fournisseur en panne,
    compte sans adresse —, le seul recours restant était que l'administrateur
    **choisisse** le mot de passe et le transmette. Il le connaîtrait alors, ce
    que la spec 05 §4 refuse, et un mot de passe transmis reste lisible aussi
    longtemps que la conversation qui le porte.
    """

    def test_le_lien_affiché_ouvre_vraiment_la_réinitialisation(self, admin_client_mfp, membre):
        """La garde qui compte : un lien qui ne marche pas est pire que rien.

        Il serait transmis, essayé, et l'utilisateur conclurait que son compte
        est cassé.
        """
        client, _ = admin_client_mfp

        response = _executer_action(client, "generate_reset_link", membre)

        message = " ".join(str(m) for m in response.context["messages"])
        assert "reinitialiser-mot-de-passe" in message

        query = message.split("reinitialiser-mot-de-passe?")[1].split()[0]
        params = dict(pair.split("=", 1) for pair in query.split("&"))

        confirmation = client.post(
            reverse("api-v1:auth:reset-password"),
            {
                "uid": params["uid"],
                "token": params["token"],
                "new_password": "un-nouveau-mot-de-passe-9",
                "new_password_confirmation": "un-nouveau-mot-de-passe-9",
            },
            content_type="application/json",
        )

        assert confirmation.status_code == 200
        membre.refresh_from_db()
        assert membre.check_password("un-nouveau-mot-de-passe-9")

    def test_générer_un_lien_ne_déconnecte_personne(self, admin_client_mfp, membre):
        """Un acte préparatoire ne change rien tant qu'on ne s'en sert pas."""
        client, _ = admin_client_mfp
        version = membre.token_version

        _executer_action(client, "generate_reset_link", membre)

        membre.refresh_from_db()
        assert membre.token_version == version
        assert membre.check_password("son-ancien-mot-de-passe-1")


class TestMotDePassePoséDepuisLAdmin:
    """Tous les chemins révoquent les sessions. Celui-ci ne le faisait pas.

    `set_password` se contente de hacher : un mot de passe changé depuis la
    fiche laissait les anciennes sessions ouvertes. Un mot de passe changé qui
    n'invalide rien n'est pas un mot de passe changé.
    """

    def _url(self, membre: User) -> str:
        return reverse("admin:auth_user_password_change", args=[membre.pk]).replace(
            "auth/user", "accounts/user"
        )

    def test_poser_un_mot_de_passe_révoque_les_sessions(self, admin_client_mfp, membre):
        client, _ = admin_client_mfp
        version = membre.token_version

        response = client.post(
            f"/admin/accounts/user/{membre.pk}/password/",
            {"password1": "un-mot-de-passe-pose-9", "password2": "un-mot-de-passe-pose-9"},
        )

        assert response.status_code == 302
        membre.refresh_from_db()
        assert membre.token_version > version
        assert membre.check_password("un-mot-de-passe-pose-9")

    def test_une_saisie_invalide_ne_touche_à_rien(self, admin_client_mfp, membre):
        """Deux mots de passe différents : le formulaire est re-rendu, pas suivi."""
        client, _ = admin_client_mfp
        version = membre.token_version

        response = client.post(
            f"/admin/accounts/user/{membre.pk}/password/",
            {"password1": "un-mot-de-passe-pose-9", "password2": "pas-le-meme-9"},
        )

        assert response.status_code == 200
        membre.refresh_from_db()
        assert membre.token_version == version
        assert membre.check_password("son-ancien-mot-de-passe-1")


class TestForcerLaReinitialisationQuandLEmailEchoue:
    """Un envoi raté ne doit jamais s'annoncer comme réussi.

    L'action révoque les sessions **avant** de tenter l'email. Si l'envoi
    échoue et qu'on annonce « lien envoyé », l'administrateur croit l'affaire
    réglée pendant que l'utilisateur vient d'être déconnecté sans aucun moyen
    de revenir. C'est arrivé en production.
    """

    def test_un_envoi_en_echec_est_annoncé_comme_tel(self, admin_client_mfp, membre, settings):
        client, _ = admin_client_mfp
        membre.email = "nico@example.com"
        membre.save(update_fields=["email"])
        # Un backend qui lève à chaque envoi : la panne du fournisseur, vue du
        # code appelant.
        settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"

        from unittest.mock import patch

        with patch("django.core.mail.EmailMultiAlternatives.send", side_effect=OSError("panne")):
            response = _executer_action(client, "force_password_reset", membre)

        message = " ".join(str(m) for m in response.context["messages"])
        assert "n'ont pas pu être envoyés" in message
        assert "lien(s) de réinitialisation envoyé(s)" not in message
        # Le message doit nommer le recours : l'utilisateur est déjà dehors.
        assert "Générer un lien" in message

    def test_un_envoi_réussi_reste_annoncé_comme_réussi(self, admin_client_mfp, membre, settings):
        client, _ = admin_client_mfp
        membre.email = "nico@example.com"
        membre.save(update_fields=["email"])
        settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"

        response = _executer_action(client, "force_password_reset", membre)

        message = " ".join(str(m) for m in response.context["messages"])
        assert "1 lien(s) de réinitialisation envoyé(s)" in message
        assert "n'ont pas pu être envoyés" not in message


class TestApresUneReinitialisationForceeQuiAEchoue:
    """La séquence réellement vécue en production, bout à bout.

    L'administrateur force la réinitialisation ; les sessions sautent, l'email
    n'arrive pas, l'utilisateur est dehors. Il reste alors à lui transmettre un
    lien — encore faut-il que ce lien fonctionne **après** ce qui vient de se
    passer.

    Il fonctionne, et pour une raison qu'il vaut mieux vérifier que supposer :
    le compte ayant une adresse, `set_unusable_password` n'a pas été appelé, et
    la révocation ne touche que `token_version`. Le jeton de Django dérive du
    hash du mot de passe, de `last_login` et de l'identifiant — aucun des trois
    n'a changé.
    """

    def test_un_lien_généré_après_coup_ouvre_toujours_la_réinitialisation(
        self, admin_client_mfp, membre, settings
    ):
        from unittest.mock import patch

        client, _ = admin_client_mfp
        membre.email = "nico@example.com"
        membre.save(update_fields=["email"])
        settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"

        with patch("django.core.mail.EmailMultiAlternatives.send", side_effect=OSError("panne")):
            _executer_action(client, "force_password_reset", membre)

        membre.refresh_from_db()
        # Le compte a une adresse : son mot de passe n'a pas été rendu
        # inutilisable, seules les sessions ont sauté.
        assert membre.has_usable_password()

        response = _executer_action(client, "generate_reset_link", membre)
        message = " ".join(str(m) for m in response.context["messages"])
        query = message.split("reinitialiser-mot-de-passe?")[1].split()[0]
        params = dict(pair.split("=", 1) for pair in query.split("&"))

        confirmation = client.post(
            reverse("api-v1:auth:reset-password"),
            {
                "uid": params["uid"],
                "token": params["token"],
                "new_password": "le-mot-de-passe-retrouve-7",
                "new_password_confirmation": "le-mot-de-passe-retrouve-7",
            },
            content_type="application/json",
        )

        assert confirmation.status_code == 200
        membre.refresh_from_db()
        assert membre.check_password("le-mot-de-passe-retrouve-7")

    def test_un_compte_sans_email_a_bien_son_mot_de_passe_neutralisé(
        self, admin_client_mfp, membre
    ):
        """L'autre branche, pour que la distinction reste vérifiée.

        Sans adresse, aucun lien n'est possible : le mot de passe est rendu
        inutilisable et l'administrateur doit en poser un depuis la fiche.
        """
        client, _ = admin_client_mfp
        assert not membre.email

        _executer_action(client, "force_password_reset", membre)

        membre.refresh_from_db()
        assert not membre.has_usable_password()
