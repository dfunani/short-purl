import boto3
import json
import time
import sys

# Initialize the Lambda client
lambda_client = boto3.client("lambda", region_name="eu-west-1")


# Print timing info to stderr so it doesn't go into the output file
def print_timing(message):
    print(message, file=sys.stderr)


# Start timing
start_time = time.time()
print_timing(f"Start time: {time.strftime('%H:%M:%S', time.localtime(start_time))}")

# Prepare the payload
with open("offer_batch_09964ed5-1dda-4d65-bfae-ec53bef98061.json", "r") as file:
    payload = json.load(file)

print_timing(f"Payload loaded: {len(payload)} items")

# Invoke the Lambda function synchronously
print_timing("Invoking Lambda function...")
lambda_invoke_start = time.time()

response = lambda_client.invoke(
    FunctionName="url_shortener_manager_test",
    InvocationType="RequestResponse",
    Payload=json.dumps(payload),
)

lambda_invoke_end = time.time()
lambda_duration = lambda_invoke_end - lambda_invoke_start
print_timing(f"Lambda execution time: {lambda_duration:.2f} seconds")

# Parse and print the response
response_payload = json.loads(response["Payload"].read().decode("utf-8"))
print(json.dumps(response_payload, indent=2))

# End timing
end_time = time.time()
total_duration = end_time - start_time
print_timing(f"End time: {time.strftime('%H:%M:%S', time.localtime(end_time))}")
print_timing(f"Total elapsed time: {total_duration:.2f} seconds")
