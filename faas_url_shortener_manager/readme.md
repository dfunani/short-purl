# URL Shortener Manager Lambda

This Lambda function generates and manages short URLs for the tyme.to domain. It creates a unique short URL for each offer ID provided in the input event, stores the mapping in DynamoDB, and returns the enriched data with the short URLs.

## Functionality

- Takes an input of offer IDs and their destination URLs
- Generates a unique 6-character short URL for each offer
- Stores the mapping in the DynamoDB url_redirects table
- Returns the original data enriched with the generated short URLs

## Input Format

```json
{
  "<offer_id1>": {
    "url": "https://destination-url.com"
  },
  "<offer_id2>": {
    "url": "https://another-url.com"
  }
}
```

## Output Format

```json
{
  "<offer_id1>": {
    "url": "https://destination-url.com",
    "short_url": "https://tyme.to/abc123"
  },
  "<offer_id2>": {
    "url": "https://another-url.com",
    "short_url": "https://tyme.to/xyz789"
  }
}
```

## Deployment

1. Create a Python virtual environment and install dependencies:
   ```
   python -m venv venv
   source venv/bin/activate  # On Windows: venv\Scripts\activate
   pip install -r requirements.txt
   ```

2. Create a deployment package:
   ```
   pip install -t ./package -r requirements.txt
   cd package
   zip -r ../deployment-package.zip .
   cd ..
   zip -g deployment-package.zip lambda_function.py
   ```

3. Deploy to AWS Lambda with the appropriate IAM role that has permissions to:
   - Read/Write to the url_redirects DynamoDB table
   - CloudWatch Logs for monitoring

   ```
   aws lambda create-function \
     --function-name url-shortener-manager \
     --runtime python3.12 \
     --handler lambda_function.lambda_handler \
     --zip-file fileb://deployment-package.zip \
     --role arn:aws:iam::<account-id>:role/lambda-url-shortener-role \
     --region eu-west-1
   ```

## Testing

You can test the function using the provided test-event.json file:

```
aws lambda invoke \
  --function-name url-shortener-manager \
  --payload file://test-event.json \
  --cli-binary-format raw-in-base64-out \
  response.json
```

