"""Unit tests for service factory functions."""

from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest

from app.factories import (
    get_bureau_service,
    get_communications_service,
    get_crm_service,
    get_databricks_service,
    get_doc_to_data_service,
    get_documents_service,
    get_lambda_service,
    get_merchant_service,
    get_merchant_session_service,
    get_message_queue_service,
    get_offer_service,
    get_otp_service,
    get_session_service,
    get_webhooks_service,
)
from app.integration.aws.lambdas import LambdaService
from app.integration.bureau import BureauService
from app.integration.crm import CRMService
from app.integration.doc_to_data import DocToDataService
from app.integration.offer import OfferService
from app.integration.otp import OTPService
from app.services.communications import CommunicationsService
from app.services.documents import DocumentsService
from app.services.merchant import MerchantService
from app.services.merchant_session import MerchantSessionService
from app.services.messages import MessageQueueService
from app.services.sessions import SessionService
from app.services.webhooks import WebhooksService


@pytest.mark.unit
class TestServiceFactories:
    def test_get_session_service(self) -> None:
        service = get_session_service(db=MagicMock())
        assert isinstance(service, SessionService)

    def test_get_communications_service(self) -> None:
        assert isinstance(get_communications_service(), CommunicationsService)

    def test_get_documents_service(self) -> None:
        service = get_documents_service(db=MagicMock())
        assert isinstance(service, DocumentsService)

    @patch("app.factories.doc_to_data.get_lambda_service")
    def test_get_doc_to_data_service(self, mock_get_lambda: MagicMock) -> None:
        mock_get_lambda.return_value = MagicMock(spec=LambdaService)
        assert isinstance(get_doc_to_data_service(), DocToDataService)

    def test_get_lambda_service(self) -> None:
        assert isinstance(get_lambda_service(), LambdaService)

    def test_get_webhooks_service(self) -> None:
        assert isinstance(get_webhooks_service(db=MagicMock()), WebhooksService)

    def test_get_otp_service(self) -> None:
        assert isinstance(get_otp_service(), OTPService)

    def test_get_bureau_service(self) -> None:
        assert isinstance(get_bureau_service(), BureauService)

    def test_get_crm_service(self) -> None:
        assert isinstance(get_crm_service(), CRMService)

    def test_get_offer_service(self) -> None:
        assert isinstance(get_offer_service(), OfferService)

    @patch("app.factories.databricks.DatabricksService")
    def test_get_databricks_service(self, mock_databricks_cls: MagicMock) -> None:
        session_id = uuid4()
        mock_instance = MagicMock()
        mock_databricks_cls.return_value = mock_instance

        result = get_databricks_service(session_id)

        mock_databricks_cls.assert_called_once_with(session_id)
        assert result is mock_instance

    def test_get_merchant_service(self) -> None:
        assert isinstance(get_merchant_service(db=MagicMock()), MerchantService)

    def test_get_merchant_session_service(self) -> None:
        assert isinstance(get_merchant_session_service(db=MagicMock()), MerchantSessionService)

    def test_get_message_queue_service(self) -> None:
        assert isinstance(get_message_queue_service(db=MagicMock()), MessageQueueService)
