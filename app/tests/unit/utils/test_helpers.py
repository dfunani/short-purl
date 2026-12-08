"""Unit tests for utility helper functions.

This module demonstrates how to test utility functions:
- Environment variable handling
- Safe variable retrieval
"""

import os

import pytest

from app.utils.helpers import (
    get_environment_variable,
    get_environment_variable_safely,
)


@pytest.mark.unit
class TestHelpers:
    """Test class for utility helper functions"""

    def test_get_environment_variable_from_secrets(self):
        """Test getting environment variable from secrets dict"""
        # Arrange
        secrets = {"db_host": "test_host", "db_port": "5432"}
        variable = "db_host"

        # Act
        result = get_environment_variable(variable, secrets)

        # Assert
        assert result == "test_host"

    def test_get_environment_variable_from_env(self):
        """Test getting environment variable from environment"""
        # Arrange
        os.environ["TEST_VAR"] = "test_value"
        variable = "TEST_VAR"

        # Act
        result = get_environment_variable(variable, None)

        # Assert
        assert result == "test_value"

        # Cleanup
        del os.environ["TEST_VAR"]

    def test_get_environment_variable_key_error(self):
        """Test getting environment variable when key doesn't exist"""
        # Arrange
        variable = "NON_EXISTENT_VAR"

        # Act & Assert
        with pytest.raises(KeyError):
            get_environment_variable(variable, None)

    def test_get_environment_variable_safely_from_secrets(self):
        """Test getting environment variable safely from secrets dict"""
        # Arrange
        secrets = {"optional_var": "optional_value"}
        variable = "optional_var"

        # Act
        result = get_environment_variable_safely(variable, secrets)

        # Assert
        assert result == "optional_value"

    def test_get_environment_variable_safely_from_env(self):
        """Test getting environment variable safely from environment"""
        # Arrange
        os.environ["OPTIONAL_VAR"] = "optional_value"
        variable = "OPTIONAL_VAR"

        # Act
        result = get_environment_variable_safely(variable, None)

        # Assert
        assert result == "optional_value"

        # Cleanup
        del os.environ["OPTIONAL_VAR"]

    def test_get_environment_variable_safely_not_found(self):
        """Test getting environment variable safely when not found"""
        # Arrange
        variable = "NON_EXISTENT_VAR"

        # Act
        result = get_environment_variable_safely(variable, None)

        # Assert
        assert result is None

    def test_get_environment_variable_safely_missing_key_in_secrets(self):
        """A key absent from the secrets dict must return None, not raise."""
        # Arrange
        secrets = {"db_host": "test_host"}
        variable = "is_communications_enabled"

        # Act
        result = get_environment_variable_safely(variable, secrets)

        # Assert
        assert result is None
