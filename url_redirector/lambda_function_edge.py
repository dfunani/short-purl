import json
import boto3
import time
from datetime import datetime

# Initialize DynamoDB client with the correct region
dynamodb = boto3.resource("dynamodb", region_name="eu-west-1")

# Reference cross-account tables using full ARNs
redirects_table = dynamodb.Table("arn:aws:dynamodb:eu-west-1:072574577947:table/url_redirects")
clicks_table = dynamodb.Table("arn:aws:dynamodb:eu-west-1:072574577947:table/url_clicks")

def lambda_handler(event, context):
    """
    Lambda@Edge function to handle URL redirects
    """
    request = event['Records'][0]['cf']['request']
    headers = request.get('headers', {})
    
    # Extract domain and path
    host = headers.get('host', [{'value': ''}])[0]['value']
    uri = request.get('uri', '/')
    short_url = uri.strip('/')
    
    if not short_url:
        return get_404_response("Short URL not provided")
    
    # Query DynamoDB for the redirect URL
    try:
        response = redirects_table.get_item(
            Key={
                'domain': host,
                'short_url': short_url
            }
        )
        
        redirect_item = response.get('Item')
        if not redirect_item:
            return get_404_response(f"No redirect found for {short_url}")
        
        # Check if redirect has expired
        valid_until = redirect_item.get('valid_until')
        current_time = int(time.time())
        
        if valid_until and current_time > valid_until:
            return get_404_response("This redirect has expired")
        
        # Log the click
        log_click(request, redirect_item)
        
        # Return redirect response
        return {
            'status': '302',
            'statusDescription': 'Found',
            'headers': {
                'location': [{
                    'key': 'Location',
                    'value': redirect_item['redirect_url']
                }],
                'cache-control': [{
                    'key': 'Cache-Control',
                    'value': 'no-cache'
                }]
            }
        }
    
    except Exception as e:
        print(f"Error: {str(e)}")
        return get_500_response(str(e))

def log_click(request, redirect_item):
    """
    Log click data to DynamoDB
    """
    cf_request = request
    headers = cf_request.get('headers', {})
    client_ip = cf_request.get('clientIp', 'unknown')
    
    # Extract important headers
    user_agent = headers.get('user-agent', [{'value': 'unknown'}])[0]['value']
    referer = headers.get('referer', [{'value': 'direct'}])[0]['value']
    accept_language = headers.get('accept-language', [{'value': 'unknown'}])[0]['value']
    
    # Get X-Forwarded-For if available
    x_forwarded_for = headers.get('x-forwarded-for', [{'value': 'unknown'}])[0]['value']
    
    # Collect request information
    click_data = {
        'id': f"{redirect_item['domain']}:{redirect_item['short_url']}:{int(time.time())}:{client_ip}",
        'timestamp': datetime.utcnow().isoformat(),
        'domain': redirect_item['domain'],
        'short_url': redirect_item['short_url'],
        'redirect_url': redirect_item['redirect_url'],
        'campaign_id': redirect_item.get('campaign_id'),
        'client_ip': client_ip,
        'user_agent': user_agent,
        'referer': referer,
        'accept_language': accept_language,
        'x_forwarded_for': x_forwarded_for,
        'method': cf_request.get('method', 'unknown'),
        'protocol': cf_request.get('protocol', 'unknown'),
        'uri': cf_request.get('uri', 'unknown'),
        'country': headers.get('cloudfront-viewer-country', [{'value': 'unknown'}])[0]['value'],
        'device_type': _detect_device_type(user_agent)
    }
    
    # Add all headers to the log as JSON
    header_data = {}
    for header_name, header_values in headers.items():
        header_data[header_name] = [h.get('value') for h in header_values]
    
    click_data['headers'] = json.dumps(header_data)
    
    # Log the data
    try:
        clicks_table.put_item(Item=click_data)
    except Exception as e:
        print(f"Error logging click: {str(e)}")

def _detect_device_type(user_agent):
    """
    Simple device type detection based on user agent
    """
    ua_lower = user_agent.lower()
    if 'mobile' in ua_lower or 'android' in ua_lower or 'iphone' in ua_lower:
        return 'mobile'
    elif 'tablet' in ua_lower or 'ipad' in ua_lower:
        return 'tablet'
    else:
        return 'desktop'

def get_404_response(message):
    """
    Generate a 404 response
    """
    return {
        'status': '404',
        'statusDescription': 'Not Found',
        'headers': {
            'content-type': [{
                'key': 'Content-Type',
                'value': 'text/html'
            }],
            'cache-control': [{
                'key': 'Cache-Control',
                'value': 'no-cache'
            }]
        },
        'body': f'<html><body><h1>404 Not Found</h1><p>{message}</p></body></html>'
    }

def get_500_response(message):
    """
    Generate a 500 response
    """
    return {
        'status': '500',
        'statusDescription': 'Internal Server Error',
        'headers': {
            'content-type': [{
                'key': 'Content-Type',
                'value': 'text/html'
            }],
            'cache-control': [{
                'key': 'Cache-Control',
                'value': 'no-cache'
            }]
        },
        'body': '<html><body><h1>500 Internal Server Error</h1><p>An error occurred processing your request.</p></body></html>'
    } 