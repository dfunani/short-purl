import json
import unittest
from unittest.mock import patch, MagicMock
import lambda_function

class TestLambdaFunction(unittest.TestCase):
    
    @patch('lambda_function.redirects_table')
    @patch('lambda_function.clicks_table')
    def test_successful_redirect(self, mock_clicks_table, mock_redirects_table):
        # Mock the DynamoDB response
        mock_redirects_table.get_item.return_value = {
            'Item': {
                'domain': 'example.com',
                'short_url': 'test',
                'redirect_url': 'https://destination.com',
                'created_at': '2023-01-01T00:00:00Z'
            }
        }
        
        # Create a test event
        event = {
            'Records': [{
                'cf': {
                    'request': {
                        'headers': {
                            'host': [{'value': 'example.com'}]
                        },
                        'uri': '/test',
                        'method': 'GET',
                        'clientIp': '192.168.1.1',
                        'protocol': 'https'
                    }
                }
            }]
        }
        
        # Call the lambda function
        response = lambda_function.lambda_handler(event, {})
        
        # Assert the response is correct
        self.assertEqual(response['status'], '302')
        self.assertEqual(response['headers']['location'][0]['value'], 'https://destination.com')
        
        # Verify click logging was called
        mock_clicks_table.put_item.assert_called_once()
    
    @patch('lambda_function.redirects_table')
    @patch('lambda_function.clicks_table')
    def test_expired_redirect(self, mock_clicks_table, mock_redirects_table):
        # Mock the DynamoDB response for an expired redirect
        import time
        current_time = int(time.time())
        expired_time = current_time - 1000  # 1000 seconds in the past
        
        mock_redirects_table.get_item.return_value = {
            'Item': {
                'domain': 'example.com',
                'short_url': 'expired',
                'redirect_url': 'https://destination.com',
                'created_at': '2023-01-01T00:00:00Z',
                'valid_until': expired_time
            }
        }
        
        # Create a test event
        event = {
            'Records': [{
                'cf': {
                    'request': {
                        'headers': {
                            'host': [{'value': 'example.com'}]
                        },
                        'uri': '/expired',
                        'method': 'GET',
                        'clientIp': '192.168.1.1'
                    }
                }
            }]
        }
        
        # Call the lambda function
        response = lambda_function.lambda_handler(event, {})
        
        # Assert the response is a 404
        self.assertEqual(response['status'], '404')
        self.assertIn('This redirect has expired', response['body'])
        
        # Verify click logging was not called
        mock_clicks_table.put_item.assert_not_called()
    
    @patch('lambda_function.redirects_table')
    def test_not_found_redirect(self, mock_redirects_table):
        # Mock the DynamoDB response for a non-existent redirect
        mock_redirects_table.get_item.return_value = {}
        
        # Create a test event
        event = {
            'Records': [{
                'cf': {
                    'request': {
                        'headers': {
                            'host': [{'value': 'example.com'}]
                        },
                        'uri': '/nonexistent',
                        'method': 'GET',
                        'clientIp': '192.168.1.1'
                    }
                }
            }]
        }
        
        # Call the lambda function
        response = lambda_function.lambda_handler(event, {})
        
        # Assert the response is a 404
        self.assertEqual(response['status'], '404')
        self.assertIn('No redirect found', response['body'])

if __name__ == '__main__':
    unittest.main() 