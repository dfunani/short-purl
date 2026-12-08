"""Unit tests for BankMappingsFactory."""

import pytest

from app.factories.mappings import BankMappingsFactory
from app.mapping.models.responses.merchant import CRMMerchantData, MerchantDataResponse
from app.mapping.types import EntityType
from app.tests.conftest import TEST_CELLPHONE, TEST_COMPANY_REG, TEST_ID_NUMBER


@pytest.mark.unit
class TestBankMappingsFactory:
    @pytest.fixture
    def factory(self) -> BankMappingsFactory:
        return BankMappingsFactory()

    def test_maps_known_bank_codes(self, factory: BankMappingsFactory) -> None:
        assert factory.get("CAP") == "Capitec"
        assert factory.get("FNB") == "FNB"
        assert factory.get("STD") == "Standard Bank"
        assert factory.get("TYM") == "TYME"

    def test_unknown_bank_name_passthrough(self, factory: BankMappingsFactory) -> None:
        assert factory.get("Standard Bank") == "Standard Bank"
        assert factory.get("Unknown Bank") == "Unknown Bank"


@pytest.mark.unit
class TestMerchantDataResponseToDict:
    def test_to_dict_maps_bank_code_and_overrides_crm_fields(self) -> None:
        response = MerchantDataResponse(
            merchant_id="merchant-1",
            id_number=TEST_ID_NUMBER,
            entity_name="Test Merchant",
            entity_type=EntityType.PTY_LIMITED,
            cellphone_number=TEST_CELLPHONE,
            company_registration_number=TEST_COMPANY_REG,
            bank_account_number="2463542612",
            bank_name="CAP",
            merchant_data=CRMMerchantData.model_validate(
                {
                    "bankInformation": {
                        "bank": "CRM Bank",
                        "bankAccountNumber": "000",
                        "bankBranchCode": "051001",
                    },
                    "businessInformation": {
                        "businessEntityType": "Old",
                        "companyRegistrationName": "CRM",
                        "companyRegistrationNumber": "CRM-REG",
                        "tradingName": "CRM Trading",
                        "vatNumber": "VAT1",
                    },
                    "contactInformation": [
                        {
                            "emailAddress": "a@example.com",
                            "idDocumentNumber": "CRM-ID",
                            "firstName": "Ada",
                            "lastName": "Lovelace",
                            "mobileNumber": "+27000000000",
                        }
                    ],
                }
            ),
        )

        payload = response.to_dict()

        assert payload["bankInformation"]["bank"] == "Capitec"
        assert payload["bankInformation"]["bankAccountNumber"] == "2463542612"
        assert payload["bankInformation"]["bankBranchCode"] == "051001"
        assert payload["businessInformation"]["businessEntityType"] == EntityType.PTY_LIMITED.value
        assert payload["businessInformation"]["companyRegistrationName"] == "Test Merchant"
        assert payload["businessInformation"]["vatNumber"] == "VAT1"
        assert payload["contactInformation"][0]["idDocumentNumber"] == TEST_ID_NUMBER
        assert payload["contactInformation"][0]["mobileNumber"] == TEST_CELLPHONE
        assert payload["merchantID"] == "merchant-1"

    def test_to_dict_keeps_none_bank_when_missing(self) -> None:
        response = MerchantDataResponse(
            merchant_id="merchant-1",
            id_number=TEST_ID_NUMBER,
            entity_name="Test Merchant",
            entity_type=EntityType.PTY_LIMITED,
            cellphone_number=TEST_CELLPHONE,
            merchant_data=CRMMerchantData(),
        )

        payload = response.to_dict()

        assert payload["bankInformation"]["bank"] is None
        assert payload["bankInformation"]["bankAccountNumber"] is None

    def test_to_dict_handles_empty_contact_information(self) -> None:
        response = MerchantDataResponse(
            merchant_id="merchant-1",
            id_number=TEST_ID_NUMBER,
            entity_name="Test Merchant",
            entity_type=EntityType.PTY_LIMITED,
            cellphone_number=TEST_CELLPHONE,
            merchant_data=CRMMerchantData.model_validate({"contactInformation": []}),
        )

        payload = response.to_dict()

        assert len(payload["contactInformation"]) == 1
        assert payload["contactInformation"][0]["idDocumentNumber"] == TEST_ID_NUMBER
        assert payload["contactInformation"][0]["mobileNumber"] == TEST_CELLPHONE
        assert payload["contactInformation"][0]["idDocumentType"] == "Identity Document"
