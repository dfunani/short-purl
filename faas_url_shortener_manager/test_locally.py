import json
import lambda_function

def main():
    # Load test event from file
    with open('test-event.json', 'r') as f:
        test_event = json.load(f)
    
    # Call the lambda handler
    print("Invoking lambda handler with test event:")
    print(json.dumps(test_event, indent=2))
    print("\nResponse:")
    
    # Invoke the lambda handler
    response = lambda_function.lambda_handler(test_event, None)
    
    # Print the response
    print(json.dumps(response, indent=2))

if __name__ == "__main__":
    main() 